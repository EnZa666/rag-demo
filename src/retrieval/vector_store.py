"""Vector store factory.

Returns a LangChain VectorStore backed by Supabase pgvector.

IMPORTANT: similarity_search_with_relevance_scores(query: str, k: int, filter=...)
(used by the retrieve node) takes a raw query string — LangChain embeds it internally.
Do NOT pre-compute the embedding before calling it.

IMPORTANT: use add_documents() to insert chunks — not .upsert() which
does not exist on the LangChain VectorStore interface.
"""
from __future__ import annotations

from langchain_core.embeddings import Embeddings
from langchain_core.vectorstores import VectorStore

from src.config import AppConfig


def build_vector_store(config: AppConfig, embedder: Embeddings, write: bool = False) -> VectorStore:
    """Build a vector store client.

    write=True uses the service role key (bypasses RLS) — for ingestion only.
    write=False uses the anon key — for query/read in the API.
    """
    if config.vector_store.provider == "supabase":
        from supabase import create_client
        from langchain_community.vectorstores import SupabaseVectorStore

        key = config.supabase_service_role_key if write else config.supabase_anon_key
        client = create_client(config.supabase_url, key)
        return SupabaseVectorStore(
            client=client,
            embedding=embedder,
            table_name=config.vector_store.table_name,
            query_name="match_chunks",
        )
    raise ValueError(f"Unknown vector store provider: {config.vector_store.provider!r}")
