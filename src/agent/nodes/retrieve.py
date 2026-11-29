"""retrieve node — vector similarity search filtered by corpus_id."""
from __future__ import annotations

from typing import Callable

from langchain_core.vectorstores import VectorStore

from src.agent.state import AgentState
from src.agent.stream_events import STAGE_RETRIEVING, emit
from src.config import AppConfig


def make_retrieve_node(
    app_config: AppConfig,
    vector_store: VectorStore,
) -> Callable[[AgentState], dict]:
    top_k = app_config.retrieval.top_k

    def retrieve(state: AgentState) -> dict:
        # Progress event for streamed /ws turns; dropped under ainvoke/invoke.
        emit({"stage": STAGE_RETRIEVING})
        # SupabaseVectorStore exposes similarity_search_with_relevance_scores.
        # Scores are already cosine similarity in [0, 1].
        results = vector_store.similarity_search_with_relevance_scores(
            state["query"],
            k=top_k,
            filter={"corpus_id": state["corpus_id"]},
        )
        chunks = [
            {
                "text": doc.page_content,
                "doc_id": doc.metadata.get("doc_id", ""),
                "source_filename": doc.metadata.get("source_filename", ""),
                "section_title": doc.metadata.get("section_title", ""),
                "similarity_score": float(score),
            }
            for doc, score in results
        ]
        return {"retrieved_chunks": chunks}

    return retrieve
