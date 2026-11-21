"""grade_relevance — conditional edge function (pure routing, no state writes).

Returns "sufficient" if any chunk exceeds the confidence threshold,
otherwise "insufficient".
"""
from __future__ import annotations

from src.agent.state import AgentState
from src.config import AppConfig


def make_grade_relevance(app_config: AppConfig):
    threshold = app_config.retrieval.confidence_threshold

    def grade_relevance(state: AgentState) -> str:
        chunks = state.get("retrieved_chunks", [])
        if not chunks:
            return "insufficient"
        best = max(c.get("similarity_score", 0.0) for c in chunks)
        return "sufficient" if best >= threshold else "insufficient"

    return grade_relevance
