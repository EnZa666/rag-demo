import pytest
from unittest.mock import MagicMock, AsyncMock

from src.config import (
    AppConfig, LLMConfig, EmbedderConfig, VectorStoreConfig,
    EscalationConfig, RetrievalConfig, RateLimitConfig, CorpusConfig, AdminConfig,
)


@pytest.fixture
def app_config() -> AppConfig:
    return AppConfig(
        llm=LLMConfig(provider="google_genai", model="gemini-2.0-flash", temperature=0.0, max_tokens=1024),
        embedder=EmbedderConfig(provider="google_genai", model="models/text-embedding-004"),
        vector_store=VectorStoreConfig(table_name="chunks", query_name="match_chunks"),
        escalation=EscalationConfig(backend="stub", slack_webhook_url=None),
        retrieval=RetrievalConfig(top_k=5, confidence_threshold=0.75),
        rate_limit=RateLimitConfig(requests_per_minute=20),
        corpus=CorpusConfig(
            ids=["customer_support", "hr_portal", "internal_it"],
            data_dir="data/corpus",
        ),
        admin=AdminConfig(api_key="test-admin-key"),
        google_api_key="test-google-key",
        supabase_url="https://test.supabase.co",
        supabase_anon_key="test-anon-key",
        supabase_db_url="postgresql://test:test@localhost:5432/test",
        slack_webhook_url=None,
        langsmith_api_key=None,
        langsmith_tracing=False,
    )


@pytest.fixture
def mock_vector_store():
    store = MagicMock()
    store.similarity_search_with_score = MagicMock(return_value=[
        (
            MagicMock(
                page_content="Our return policy allows returns within 30 days of purchase.",
                metadata={"doc_id": "doc1", "section_title": "Returns", "source_filename": "returns.md", "corpus_id": "customer_support"},
            ),
            0.92,
        )
    ])
    return store


@pytest.fixture
def mock_llm():
    llm = MagicMock()
    response = MagicMock()
    response.content = (
        "You can return products within 30 days of purchase.\n"
        "Sources: [Returns Policy — Returns]"
    )
    llm.invoke = MagicMock(return_value=response)
    return llm
