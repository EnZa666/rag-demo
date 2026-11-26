"""Loads config/config.yaml and .env into a typed AppConfig dataclass.

All other modules receive an AppConfig instance by injection — none
import os.environ directly.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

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


def load_config(config_path: Path | None = None) -> AppConfig:
    """Load config/config.yaml + .env into AppConfig.

    Raises ValueError if any required secret is missing, or if
    SESSION_TOKEN_SECRET is shorter than MIN_SESSION_TOKEN_SECRET_BYTES.
    """
    path = config_path or _ROOT / "config" / "config.yaml"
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
    )
