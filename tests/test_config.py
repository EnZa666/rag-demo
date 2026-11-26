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
    assert raw["retrieval"]["top_k"] == 5


def test_load_config_without_vector_store_top_k(secrets):
    config = load_config(_REPO_CONFIG)
    assert config.retrieval.top_k == 5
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
