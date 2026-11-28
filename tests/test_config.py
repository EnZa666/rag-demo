"""Config loading: retrieval.top_k as single source, auth block and required auth secrets."""
from pathlib import Path

import pytest
import yaml

from src.config import AuthConfig, VectorStoreConfig, load_config

_REPO_CONFIG = Path(__file__).parent.parent / "config" / "config.yaml"

_SECRETS = {
    "SUPABASE_URL": "https://test.supabase.co",
    "SUPABASE_ANON_KEY": "anon",
    "SUPABASE_DB_URL": "postgresql://t:t@localhost/t",
    "SUPABASE_SERVICE_ROLE_KEY": "service",
    "ADMIN_API_KEY": "admin",
    "CHAT_API_KEY": "chat-key",
    "SESSION_TOKEN_SECRET": "s" * 32,
}


@pytest.fixture
def secrets(monkeypatch):
    for k, v in _SECRETS.items():
        monkeypatch.setenv(k, v)


def test_repo_config_has_no_vector_store_top_k():
    raw = yaml.safe_load(_REPO_CONFIG.read_text())
    assert "top_k" not in raw["vector_store"]
    assert raw["retrieval"]["top_k"] == 8


def test_load_config_without_vector_store_top_k(secrets):
    config = load_config(_REPO_CONFIG)
    assert config.retrieval.top_k == 8
    assert not hasattr(config.vector_store, "top_k")
    assert config.rate_limit.requests_per_minute == 20


def test_vector_store_config_rejects_top_k():
    with pytest.raises(TypeError):
        VectorStoreConfig(provider="supabase", table_name="chunks", top_k=5)  # type: ignore[call-arg]


def test_migration_dimension_matches_embedder_dimension(secrets):
    config = load_config(_REPO_CONFIG)
    sql = (Path(__file__).parent.parent / "migrations" / "001_create_chunks_table.sql").read_text()
    dim = config.embedder.dimension
    assert sql.count(f"vector({dim})") == 2
    assert "vector(768)" not in sql


# ── auth (PER-8) ──────────────────────────────────────────────────────────────

def test_load_config_reads_auth_block_and_secrets(secrets):
    config = load_config(_REPO_CONFIG)
    assert config.auth == AuthConfig(session_token_ttl_seconds=1800, token_requests_per_minute=10)
    assert config.chat_api_key == "chat-key"
    assert config.session_token_secret == "s" * 32


@pytest.mark.parametrize("name", ["CHAT_API_KEY", "SESSION_TOKEN_SECRET"])
@pytest.mark.parametrize("value", [None, ""])
def test_load_config_requires_auth_secret(secrets, monkeypatch, name, value):
    if value is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=name):
        load_config(_REPO_CONFIG)


@pytest.mark.parametrize("secret", ["s" * 31, "é" * 15])  # 31 and 30 bytes
def test_load_config_rejects_short_session_token_secret(secrets, monkeypatch, secret):
    monkeypatch.setenv("SESSION_TOKEN_SECRET", secret)
    with pytest.raises(ValueError, match="SESSION_TOKEN_SECRET.*at least 32 bytes"):
        load_config(_REPO_CONFIG)


def test_load_config_counts_secret_length_in_bytes(secrets, monkeypatch):
    # 16 characters, 32 bytes in UTF-8.
    monkeypatch.setenv("SESSION_TOKEN_SECRET", "é" * 16)
    assert load_config(_REPO_CONFIG).session_token_secret == "é" * 16


def test_auth_secrets_hidden_from_repr(secrets):
    text = repr(load_config(_REPO_CONFIG))
    assert "chat-key" not in text
    assert "s" * 32 not in text


# ── CORS_ALLOWED_ORIGINS (PER-15) ─────────────────────────────────────────────


def test_cors_allowed_origins_defaults_to_empty(secrets, monkeypatch):
    monkeypatch.delenv("CORS_ALLOWED_ORIGINS", raising=False)
    assert load_config(_REPO_CONFIG).cors_allowed_origins == []
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", " , ")
    assert load_config(_REPO_CONFIG).cors_allowed_origins == []


def test_cors_allowed_origins_parsed_like_browser_origins(secrets, monkeypatch):
    monkeypatch.setenv(
        "CORS_ALLOWED_ORIGINS",
        " https://www.client.com, HTTPS://Client.com:443 ,http://localhost:8000,"
        "https://www.client.com,http://[::1]:8000",
    )
    assert load_config(_REPO_CONFIG).cors_allowed_origins == [
        "https://www.client.com",
        "https://client.com",
        "http://localhost:8000",
        "http://[::1]:8000",
    ]


@pytest.mark.parametrize(
    "value",
    [
        "*",
        "https://www.client.com,*",
        "https://*.client.com",
        "https://www.client.com/",
        "https://www.client.com/api",
        "https://www.client.com?x=1",
        "https://www.client.com#x",
        "www.client.com",
        "ftp://www.client.com",
        "https://user:pw@www.client.com",
        "https://www.client.com:99999",
        "https://",
    ],
)
def test_cors_allowed_origins_rejects_non_origins(secrets, monkeypatch, value):
    """AC-13: '*' or a value with a path (or anything but scheme://host[:port])."""
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", value)
    with pytest.raises(ValueError, match="CORS_ALLOWED_ORIGINS"):
        load_config(_REPO_CONFIG)


# ── TRUSTED_PROXY_HOPS (PER-22) ───────────────────────────────────────────────


@pytest.mark.parametrize("value,expected", [("", 0), ("0", 0), ("1", 1), (" 2 ", 2), ("5", 5)])
def test_trusted_proxy_hops_parsed(secrets, monkeypatch, value, expected):
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", value)
    assert load_config(_REPO_CONFIG).trusted_proxy_hops == expected


def test_trusted_proxy_hops_defaults_to_zero(secrets, monkeypatch):
    monkeypatch.delenv("TRUSTED_PROXY_HOPS", raising=False)
    assert load_config(_REPO_CONFIG).trusted_proxy_hops == 0


@pytest.mark.parametrize("value", ["-1", "6", "1.5", "one", "*"])
def test_trusted_proxy_hops_rejects_bad_values(secrets, monkeypatch, value):
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", value)
    with pytest.raises(ValueError, match="TRUSTED_PROXY_HOPS"):
        load_config(_REPO_CONFIG)


# ── PER-41: search RPC, chunking style and RAG_CONFIG_PATH ──────────────────

def test_repo_config_keeps_the_live_retrieval_setup(secrets, monkeypatch):
    """The live demo stays on the original table, RPC, chunking and K until the owner switches it."""
    monkeypatch.delenv("RAG_CONFIG_PATH", raising=False)
    config = load_config()
    assert config.vector_store.table_name == "chunks"
    assert config.vector_store.query_name == "match_chunks"
    assert config.vector_store.chunking == "section"
    assert config.retrieval.top_k == 8


def test_vector_store_config_defaults():
    config = VectorStoreConfig(provider="supabase", table_name="chunks")
    assert config.query_name == "match_chunks"
    assert config.chunking == "section"


def test_rag_config_path_selects_another_yaml(secrets, monkeypatch, tmp_path):
    raw = yaml.safe_load(_REPO_CONFIG.read_text())
    raw["vector_store"].update(
        table_name="chunks_exp", query_name="match_chunks_exp", chunking="titled"
    )
    raw["retrieval"]["top_k"] = 12
    path = tmp_path / "exp.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    monkeypatch.setenv("RAG_CONFIG_PATH", str(path))

    config = load_config()
    assert (config.vector_store.table_name, config.vector_store.query_name) == (
        "chunks_exp", "match_chunks_exp",
    )
    assert config.vector_store.chunking == "titled"
    assert config.retrieval.top_k == 12
    # An explicit path still wins over the environment variable.
    assert load_config(_REPO_CONFIG).vector_store.table_name == "chunks"
