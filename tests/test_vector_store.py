"""PER-29: the vector store asks match_chunks for k rows.

The fake Supabase client below behaves like the live match_chunks RPC: it
returns `match_count` rows, or 5 when match_count is not sent (the live
default), and PostgREST then applies .limit(). No network.
"""
from __future__ import annotations

from typing import Any

import pytest
from langchain_community.vectorstores import SupabaseVectorStore

from src.retrieval import vector_store as vs_module
from src.retrieval.vector_store import build_vector_store

LIVE_DEFAULT_MATCH_COUNT = 5
QUERY_VECTOR = [0.1, 0.2, 0.3]


def _rows(n: int) -> list[dict[str, Any]]:
    return [
        {
            "id": i,
            "content": f"passage {i}",
            "metadata": {"doc_id": f"doc-{i}", "section_title": f"Section {i}", "corpus_id": "internal_it"},
            "similarity": round(0.9 - i * 0.01, 4),
        }
        for i in range(n)
    ]


class _Response:
    def __init__(self, data: list[dict[str, Any]]) -> None:
        self.data = data


class _QueryParams:
    """Stands in for the PostgREST query params (httpx.QueryParams.set returns a copy)."""

    def __init__(self, values: dict[str, str] | None = None) -> None:
        self.values = dict(values or {})

    def set(self, key: str, value: str) -> "_QueryParams":
        return _QueryParams({**self.values, key: value})


class _RpcBuilder:
    def __init__(self, client: "FakeSupabase", name: str, args: dict[str, Any]) -> None:
        self.client = client
        self.name = name
        self.args = args  # the RPC's JSON body
        self.params = _QueryParams()
        self._limit: int | None = None

    def limit(self, n: int) -> "_RpcBuilder":
        self._limit = n
        return self

    def execute(self) -> _Response:
        self.client.calls.append({
            "name": self.name, "params": self.args, "limit": self._limit,
            "query_params": self.params.values,
        })
        rows = self.client.rows[: self.args.get("match_count", LIVE_DEFAULT_MATCH_COUNT)]
        if self._limit is not None:
            rows = rows[: self._limit]
        return _Response(rows)


class FakeSupabase:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.calls: list[dict[str, Any]] = []

    def rpc(self, name: str, params: dict[str, Any]) -> _RpcBuilder:
        return _RpcBuilder(self, name, params)


class FakeEmbedder:
    def embed_query(self, text: str) -> list[float]:
        return list(QUERY_VECTOR)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [list(QUERY_VECTOR) for _ in texts]


@pytest.fixture
def store_and_client(app_config, monkeypatch):
    """The store exactly as build_vector_store makes it, on a fake client."""
    client = FakeSupabase(_rows(60))
    import supabase

    monkeypatch.setattr(supabase, "create_client", lambda url, key: client)
    return build_vector_store(app_config, FakeEmbedder()), client


def test_search_sends_match_count_k_query_and_filter(store_and_client):
    """AC-1."""
    store, client = store_and_client
    store.similarity_search_with_relevance_scores(
        "approved cloud storage", k=20, filter={"corpus_id": "internal_it"}
    )
    assert client.calls == [{
        "name": "match_chunks",
        "params": {"query_embedding": QUERY_VECTOR, "match_count": 20, "filter": {"corpus_id": "internal_it"}},
        "limit": 20,
        "query_params": {},
    }]


@pytest.mark.parametrize("k", [1, 5, 8, 20])
def test_search_returns_k_documents_in_order_with_fields(store_and_client, k):
    """AC-2: k above the RPC's default of 5 is honoured; order and fields are kept."""
    store, _ = store_and_client
    results = store.similarity_search_with_relevance_scores(
        "q", k=k, filter={"corpus_id": "internal_it"}
    )
    assert len(results) == k
    expected = _rows(k)
    assert [doc.page_content for doc, _ in results] == [r["content"] for r in expected]
    assert [doc.metadata for doc, _ in results] == [r["metadata"] for r in expected]
    assert [score for _, score in results] == [r["similarity"] for r in expected]


def test_search_returns_fewer_when_corpus_is_smaller(app_config, monkeypatch):
    client = FakeSupabase(_rows(3))
    import supabase

    monkeypatch.setattr(supabase, "create_client", lambda url, key: client)
    store = build_vector_store(app_config, FakeEmbedder())
    assert len(store.similarity_search_with_relevance_scores("q", k=20, filter={"corpus_id": "x"})) == 3


def test_rows_with_empty_content_are_dropped(app_config, monkeypatch):
    rows = _rows(4)
    rows[1]["content"] = ""
    client = FakeSupabase(rows)
    import supabase

    monkeypatch.setattr(supabase, "create_client", lambda url, key: client)
    store = build_vector_store(app_config, FakeEmbedder())
    results = store.similarity_search_with_relevance_scores("q", k=4, filter={"corpus_id": "x"})
    assert [doc.page_content for doc, _ in results] == ["passage 0", "passage 2", "passage 3"]


def test_score_threshold_still_applies(store_and_client):
    store, _ = store_and_client
    results = store.similarity_search_by_vector_with_relevance_scores(
        QUERY_VECTOR, k=10, filter={"corpus_id": "internal_it"}, score_threshold=0.875
    )
    assert [score for _, score in results] == [0.9, 0.89, 0.88]


def test_no_filter_sends_no_filter_param(store_and_client):
    store, client = store_and_client
    store.similarity_search_with_relevance_scores("q", k=7)
    assert client.calls[0]["params"] == {"query_embedding": QUERY_VECTOR, "match_count": 7}


def test_in_filter_becomes_postgrest_filter(store_and_client):
    store, client = store_and_client
    store.similarity_search_with_relevance_scores("q", k=5, filter={"doc_id": {"$in": ["a", "b"]}})
    assert client.calls[0]["query_params"] == {"and": "(metadata->>doc_id IN ('a','b'))"}


def test_plain_langchain_store_is_capped_at_the_rpc_default():
    """Documents the bug: LangChain's own store gets 5 rows for k=20 from this RPC."""
    client = FakeSupabase(_rows(60))
    store = SupabaseVectorStore(
        client=client, embedding=FakeEmbedder(), table_name="chunks", query_name="match_chunks"
    )
    results = store.similarity_search_with_relevance_scores("q", k=20, filter={"corpus_id": "internal_it"})
    assert len(results) == LIVE_DEFAULT_MATCH_COUNT
    assert "match_count" not in client.calls[0]["params"]


def test_factory_returns_the_match_count_store(store_and_client):
    store, _ = store_and_client
    assert isinstance(store, vs_module.MatchCountSupabaseVectorStore)


def test_search_calls_the_configured_rpc(app_config, monkeypatch):
    """PER-41: vector_store.query_name picks the RPC, so an experiment can use its own table."""
    from dataclasses import replace

    import supabase

    client = FakeSupabase(_rows(3))
    monkeypatch.setattr(supabase, "create_client", lambda url, key: client)
    config = replace(
        app_config,
        vector_store=replace(app_config.vector_store, table_name="chunks_exp", query_name="match_chunks_exp"),
    )
    store = build_vector_store(config, FakeEmbedder())
    store.similarity_search_with_relevance_scores("q", k=3, filter={"corpus_id": "internal_it"})
    assert [c["name"] for c in client.calls] == ["match_chunks_exp"]
    assert store.table_name == "chunks_exp"
