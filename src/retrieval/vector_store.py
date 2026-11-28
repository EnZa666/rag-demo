"""Vector store factory.

Returns a LangChain VectorStore backed by Supabase pgvector.

IMPORTANT: similarity_search_with_relevance_scores(query: str, k: int, filter=...)
(used by the retrieve node) takes a raw query string — LangChain embeds it internally.
Do NOT pre-compute the embedding before calling it.

IMPORTANT: use add_documents() to insert chunks — not .upsert() which
does not exist on the LangChain VectorStore interface.
"""
from __future__ import annotations

import warnings
from typing import Any, Dict, List, Optional, Tuple

from langchain_community.vectorstores import SupabaseVectorStore
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.vectorstores import VectorStore

from src.config import AppConfig


class MatchCountSupabaseVectorStore(SupabaseVectorStore):
    """SupabaseVectorStore that asks the match RPC for k rows.

    LangChain's SupabaseVectorStore calls the RPC with only query_embedding
    and filter, then applies .limit(k). It never sends match_count, so the
    RPC returns its own default number of rows (5 for the live match_chunks)
    and k above that default has no effect. This override sends
    match_count=k. Everything else matches LangChain 0.4.2: "$in" filters
    become a PostgREST filter, rows with empty content are dropped, and
    score_threshold is applied.
    """

    def similarity_search_by_vector_with_relevance_scores(
        self,
        query: List[float],
        k: int,
        filter: Optional[Dict[str, Any]] = None,
        postgrest_filter: Optional[str] = None,
        score_threshold: Optional[float] = None,
    ) -> List[Tuple[Document, float]]:
        if filter:
            for key, value in filter.items():
                if isinstance(value, dict) and "$in" in value:
                    values_str = ",".join(f"'{str(v)}'" for v in value["$in"])
                    new_filter = f"metadata->>{key} IN ({values_str})"
                    if postgrest_filter:
                        postgrest_filter = f"({postgrest_filter}) and ({new_filter})"
                    else:
                        postgrest_filter = new_filter

        params: Dict[str, Any] = {"query_embedding": query, "match_count": k}
        if filter:
            params["filter"] = filter
        query_builder = self._client.rpc(self.query_name, params)
        if postgrest_filter:
            query_builder.params = query_builder.params.set("and", f"({postgrest_filter})")
        res = query_builder.limit(k).execute()

        match_result = [
            (
                Document(metadata=row.get("metadata", {}), page_content=row.get("content", "")),
                row.get("similarity", 0.0),
            )
            for row in res.data
            if row.get("content")
        ]
        if score_threshold is not None:
            match_result = [(d, s) for d, s in match_result if s >= score_threshold]
            if not match_result:
                warnings.warn(
                    "No relevant docs were retrieved using the relevance score"
                    f" threshold {score_threshold}"
                )
        return match_result


def build_vector_store(config: AppConfig, embedder: Embeddings, write: bool = False) -> VectorStore:
    """Build a vector store client.

    write=True uses the service role key (bypasses RLS) — for ingestion only.
    write=False uses the anon key — for query/read in the API.
    """
    if config.vector_store.provider == "supabase":
        from supabase import create_client

        key = config.supabase_service_role_key if write else config.supabase_anon_key
        client = create_client(config.supabase_url, key)
        return MatchCountSupabaseVectorStore(
            client=client,
            embedding=embedder,
            table_name=config.vector_store.table_name,
            query_name=config.vector_store.query_name,
        )
    raise ValueError(f"Unknown vector store provider: {config.vector_store.provider!r}")
