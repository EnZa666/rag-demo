import pytest
from unittest.mock import MagicMock, AsyncMock

from src.config import (
    AppConfig, LLMConfig, EmbedderConfig, VectorStoreConfig,
    EscalationConfig, RetrievalConfig, RateLimitConfig, CorpusConfig, AdminConfig,
    AuthConfig,
)

CHAT_API_KEY = "test-chat-api-key-0123456789abcdef"
SESSION_TOKEN_SECRET = "test-session-token-secret-0123456789abcdef"


@pytest.fixture
def app_config() -> AppConfig:
    return AppConfig(
        llm=LLMConfig(provider="google_genai", model="gemini-2.0-flash", temperature=0.0),
        embedder=EmbedderConfig(
            provider="google_genai", model="models/text-embedding-004", dimension=1024
        ),
        vector_store=VectorStoreConfig(provider="supabase", table_name="chunks"),
        escalation=EscalationConfig(backend="stub", demo_workspace_join_url=""),
        retrieval=RetrievalConfig(top_k=5, confidence_threshold=0.75),
        rate_limit=RateLimitConfig(requests_per_minute=20),
        corpus=CorpusConfig(
            ids=["customer_support", "hr_portal", "internal_it"],
            paths={},
        ),
        admin=AdminConfig(max_upload_bytes=10485760, allowed_extensions=[".md"]),
        auth=AuthConfig(session_token_ttl_seconds=1800, token_requests_per_minute=10),
        google_api_key="test-google-key",
        supabase_url="https://test.supabase.co",
        supabase_anon_key="test-anon-key",
        supabase_db_url="postgresql://test:test@localhost:5432/test",
        supabase_service_role_key="test-service-role-key",
        admin_api_key="test-admin-key",
        chat_api_key=CHAT_API_KEY,
        session_token_secret=SESSION_TOKEN_SECRET,
    )


@pytest.fixture
def mock_vector_store():
    store = MagicMock()
    # The retrieve node uses similarity_search_with_relevance_scores (cosine similarity in [0, 1]).
    store.similarity_search_with_relevance_scores = MagicMock(return_value=[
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
    llm.response = response

    async def stream(messages):
        # The generate node reads the model with astream (PER-53).
        yield MagicMock(content=llm.response.content)

    llm.astream = MagicMock(side_effect=stream)
    return llm
