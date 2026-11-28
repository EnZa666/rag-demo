"""Loads config/config.yaml and .env into a typed AppConfig dataclass.

All other modules receive an AppConfig instance by injection — none
import os.environ directly.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from dotenv import load_dotenv

# Load .env at import time so os.getenv works everywhere after this module loads.
load_dotenv()

_ROOT = Path(__file__).parent.parent


@dataclass
class LLMConfig:
    provider: str
    model: str
    temperature: float
    api_base_url: str = ""


@dataclass
class EmbedderConfig:
    provider: str
    model: str
    dimension: int
    output_dimensionality: int | None = None
    api_base_url: str = ""


@dataclass
class VectorStoreConfig:
    provider: str
    table_name: str
    # The search RPC. A copy pointing at an experimental table lets the
    # retrieval eval or a local server try a new chunking without the live table.
    query_name: str = "match_chunks"
    # How documents are chunked when ingested into this table: "section" or
    # "titled" (see src/ingestion/chunker.py).
    chunking: str = "section"


@dataclass
class EscalationConfig:
    backend: str
    demo_workspace_join_url: str


@dataclass
class RetrievalConfig:
    confidence_threshold: float
    top_k: int


@dataclass
class RateLimitConfig:
    requests_per_minute: int


@dataclass
class CorpusConfig:
    ids: list[str]
    paths: dict[str, str]


@dataclass
class AdminConfig:
    max_upload_bytes: int
    allowed_extensions: list[str]


@dataclass
class AuthConfig:
    session_token_ttl_seconds: int
    token_requests_per_minute: int


# Minimum length of SESSION_TOKEN_SECRET, in bytes (HMAC-SHA256 key).
MIN_SESSION_TOKEN_SECRET_BYTES = 32


@dataclass
class AppConfig:
    llm: LLMConfig
    embedder: EmbedderConfig
    vector_store: VectorStoreConfig
    escalation: EscalationConfig
    retrieval: RetrievalConfig
    rate_limit: RateLimitConfig
    corpus: CorpusConfig
    admin: AdminConfig
    auth: AuthConfig

    # Secrets — read from environment, never from config.yaml
    supabase_url: str = field(repr=False)
    supabase_anon_key: str = field(repr=False)
    supabase_db_url: str = field(repr=False)
    supabase_service_role_key: str = field(repr=False)
    admin_api_key: str = field(repr=False)
    chat_api_key: str = field(repr=False)
    session_token_secret: str = field(repr=False)
    google_api_key: str = field(repr=False, default="")
    ark_api_key: str = field(repr=False, default="")
    slack_webhook_url: str = field(repr=False, default="")
    langsmith_api_key: str = field(repr=False, default="")
    langsmith_tracing: bool = False
    # Browser origins allowed to call the API cross-origin (CORS_ALLOWED_ORIGINS).
    # Empty means same-origin only.
    cors_allowed_origins: list[str] = field(default_factory=list)
    # How many proxies in front of the app append to X-Forwarded-For
    # (TRUSTED_PROXY_HOPS). 0 means the rate-limit key is the peer address.
    trusted_proxy_hops: int = 0


MAX_TRUSTED_PROXY_HOPS = 5


def parse_trusted_proxy_hops(value: str) -> int:
    """Parse TRUSTED_PROXY_HOPS: a whole number from 0 to MAX_TRUSTED_PROXY_HOPS.

    Empty means 0. Like parse_cors_allowed_origins, the app also calls this when
    it is built, because the rate limiter's key function is fixed then.
    """
    value = value.strip()
    if not value:
        return 0
    if not value.isdigit() or int(value) > MAX_TRUSTED_PROXY_HOPS:
        raise ValueError(
            f"TRUSTED_PROXY_HOPS must be a whole number from 0 to {MAX_TRUSTED_PROXY_HOPS}, "
            f"got {value!r}. Use 1 on Cloud Run."
        )
    return int(value)


_DEFAULT_PORTS = {"http": 80, "https": 443}


def parse_cors_allowed_origins(value: str) -> list[str]:
    """Parse CORS_ALLOWED_ORIGINS: comma-separated `scheme://host[:port]` origins.

    Kept separate from load_config() because the CORS middleware is added when
    the app is built, before lifespan loads the config; both call this.

    Origins are returned the way browsers send them in the `Origin` header:
    lowercase, with no default port. An empty value gives an empty list.
    Raises ValueError for `*`, a path, query, fragment or credentials, or a
    scheme other than http/https.
    """
    origins: list[str] = []
    for item in value.split(","):
        item = item.strip()
        if not item:
            continue
        if "*" in item:
            raise ValueError(
                "CORS_ALLOWED_ORIGINS must list exact origins; '*' is not allowed."
            )
        parts = urlsplit(item)
        try:
            port = parts.port
        except ValueError:
            port = -1
        if (
            parts.scheme.lower() not in _DEFAULT_PORTS
            or not parts.hostname
            or port == -1
            or parts.path
            or parts.query
            or parts.fragment
            or "@" in parts.netloc
        ):
            raise ValueError(
                f"CORS_ALLOWED_ORIGINS entry {item!r} is not an origin: use "
                "scheme://host[:port] with an http or https scheme and no path, "
                "for example https://www.client.com"
            )
        scheme = parts.scheme.lower()
        host = parts.hostname.lower()
        if ":" in host:  # IPv6 literal: urlsplit drops the brackets
            host = f"[{host}]"
        origin = f"{scheme}://{host}"
        if port is not None and port != _DEFAULT_PORTS[scheme]:
            origin += f":{port}"
        if origin not in origins:
            origins.append(origin)
    return origins


def load_config(config_path: Path | None = None) -> AppConfig:
    """Load config/config.yaml + .env into AppConfig.

    Raises ValueError if any required secret is missing, or if
    SESSION_TOKEN_SECRET is shorter than MIN_SESSION_TOKEN_SECRET_BYTES, or if
    CORS_ALLOWED_ORIGINS is not a list of origins (see parse_cors_allowed_origins), or
    if TRUSTED_PROXY_HOPS is not 0-5 (see parse_trusted_proxy_hops).

    With no config_path, RAG_CONFIG_PATH names the YAML file when set (for
    local experiments); otherwise config/config.yaml is used.
    """
    env_path = os.getenv("RAG_CONFIG_PATH", "").strip()
    path = config_path or (Path(env_path) if env_path else _ROOT / "config" / "config.yaml")
    with open(path) as f:
        raw = yaml.safe_load(f)

    def _require(name: str) -> str:
        value = os.getenv(name, "")
        if not value:
            raise ValueError(
                f"Required environment variable {name!r} is not set. "
                "Copy .env.example to .env and fill in the values."
            )
        return value

    session_token_secret = _require("SESSION_TOKEN_SECRET")
    if len(session_token_secret.encode()) < MIN_SESSION_TOKEN_SECRET_BYTES:
        raise ValueError(
            "Environment variable 'SESSION_TOKEN_SECRET' must be at least "
            f"{MIN_SESSION_TOKEN_SECRET_BYTES} bytes. Generate one with: "
            'python -c "import secrets; print(secrets.token_urlsafe(32))"'
        )

    return AppConfig(
        llm=LLMConfig(**raw["llm"]),
        embedder=EmbedderConfig(**raw["embedder"]),
        vector_store=VectorStoreConfig(**raw["vector_store"]),
        escalation=EscalationConfig(**raw["escalation"]),
        retrieval=RetrievalConfig(**raw["retrieval"]),
        rate_limit=RateLimitConfig(**raw["rate_limit"]),
        corpus=CorpusConfig(**raw["corpus"]),
        admin=AdminConfig(**raw["admin"]),
        auth=AuthConfig(**raw["auth"]),
        supabase_url=_require("SUPABASE_URL"),
        supabase_anon_key=_require("SUPABASE_ANON_KEY"),
        supabase_db_url=_require("SUPABASE_DB_URL"),
        supabase_service_role_key=_require("SUPABASE_SERVICE_ROLE_KEY"),
        admin_api_key=_require("ADMIN_API_KEY"),
        chat_api_key=_require("CHAT_API_KEY"),
        session_token_secret=session_token_secret,
        google_api_key=os.getenv("GOOGLE_API_KEY", ""),
        ark_api_key=os.getenv("ARK_API_KEY", ""),
        slack_webhook_url=os.getenv("SLACK_WEBHOOK_URL", ""),
        langsmith_api_key=os.getenv("LANGSMITH_API_KEY", ""),
        langsmith_tracing=os.getenv("LANGSMITH_TRACING", "false").lower() == "true",
        cors_allowed_origins=parse_cors_allowed_origins(os.getenv("CORS_ALLOWED_ORIGINS", "")),
        trusted_proxy_hops=parse_trusted_proxy_hops(os.getenv("TRUSTED_PROXY_HOPS", "")),
    )
