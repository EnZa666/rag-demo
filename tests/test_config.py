"""Config loading: vector_store.top_k removed, retrieval.top_k is the single source."""
from pathlib import Path

import pytest
import yaml

from src.config import VectorStoreConfig, load_config

_REPO_CONFIG = Path(__file__).parent.parent / "config" / "config.yaml"

_SECRETS = {
    "SUPABASE_URL": "https://test.supabase.co",
    "SUPABASE_ANON_KEY": "anon",
    "SUPABASE_DB_URL": "postgresql://t:t@localhost/t",
    "SUPABASE_SERVICE_ROLE_KEY": "service",
    "ADMIN_API_KEY": "admin",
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
