"""Vector store factory.

Returns a LangChain VectorStore backed by Supabase pgvector.

IMPORTANT: similarity_search_with_score(query: str, k: int, filter=...)
takes a raw query string — LangChain embeds it internally.
Do NOT pre-compute the embedding before calling it.

IMPORTANT: use add_documents() to insert chunks — not .upsert() which
does not exist on the LangChain VectorStore interface.
"""
from __future__ import annotations

from langchain_core.embeddings import Embeddings
from langchain_core.vectorstores import VectorStore

from src.config import AppConfig


def build_vector_store(config: AppConfig, embedder: Embeddings) -> VectorStore:
    if config.vector_store.provider == "supabase":
        from supabase import create_client
        from langchain_community.vectorstores import SupabaseVectorStore

        client = create_client(config.supabase_url, config.supabase_anon_key)
        return SupabaseVectorStore(
            client=client,
            embedding=embedder,
            table_name=config.vector_store.table_name,
            query_name="match_chunks",  # RPC function name (see migration)
        )
    raise ValueError(f"Unknown vector store provider: {config.vector_store.provider!r}")
