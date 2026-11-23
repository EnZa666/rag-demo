"""grade_relevance — conditional edge function (pure routing, no state writes).

Returns "sufficient" if any chunk exceeds the confidence threshold,
otherwise "insufficient".
"""
from __future__ import annotations
import logging

from src.agent.state import AgentState
from src.config import AppConfig

logger = logging.getLogger(__name__)


def make_grade_relevance(app_config: AppConfig):
    threshold = app_config.retrieval.confidence_threshold

    # grade_relevance.py — replace the grade_relevance function body:
    def grade_relevance(state: AgentState) -> str:
        chunks = state.get("retrieved_chunks", [])
        if not chunks:
            logger.info("grade_relevance: no chunks retrieved")
            return "insufficient"

        scores = [c.get("similarity_score", 0.0) for c in chunks]
        best = max(scores)
        logger.info("grade_relevance: best=%.3f threshold=%.3f chunks=%d", best, threshold, len(chunks))

        # Primary: any single chunk clears the threshold
        if best >= threshold:
            return "sufficient"

        # Secondary: distributed-fact fallback — multiple chunks with moderate signal
        # Handles questions whose answer spans several docs (no single chunk wins)
        floor = threshold * 0.6          # 0.15 at current threshold=0.25
        above_floor = sum(1 for s in scores if s >= floor)
        if above_floor >= 3:
            logger.info("grade_relevance: distributed-fact path, %d chunks above floor %.3f", above_floor, floor)
            return "sufficient"

        return "insufficient"
    return grade_relevance
