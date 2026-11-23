"""check_confidence — split into a node (writes state) and a routing function.

LangGraph conditional edge functions are PURE routing callbacks — they cannot
write to state. So:
  - check_confidence_node  →  add_node  (writes state["confidence"])
  - make_route_confidence  →  factory; returned fn used as conditional edge
"""
from __future__ import annotations
from typing import Callable

from src.agent.state import AgentState
from src.config import AppConfig


def check_confidence_node(state: AgentState) -> dict:
    """Node: compute and write confidence from retrieved chunk scores."""
    chunks = state.get("retrieved_chunks", [])
    confidence = max(
        (c.get("similarity_score", 0.0) for c in chunks), default=0.0
    )
    return {"confidence": float(confidence)}


def make_route_confidence(app_config: AppConfig) -> Callable[[AgentState], str]:
    """Factory: returns a conditional-edge function that routes post-generation.

    Routes "confident" if the LLM produced at least one citation — meaning it
    found retrievable grounding in the corpus. Routes "uncertain" (→ refuse)
    if citations is empty, which covers both truly out-of-domain queries and
    cases where retrieval found chunks but the LLM couldn't ground an answer.

    The floor-score fallback was removed: it allowed off-domain queries whose
    corpus chunks happened to score above the floor to leak through to a soft
    LLM refusal instead of the pipeline refuse node, breaking refusal evals.
    The distributed-fact path is handled entirely by grade_relevance; once a
    query clears that gate the LLM cites properly and this check is redundant.
    """
    # app_config retained in signature for consistency with make_grade_relevance
    # and to allow future threshold-aware routing without changing graph.py.
    _ = app_config

    def route_confidence(state: AgentState) -> str:
        if state.get("citations"):
            return "confident"
        return "uncertain"

    return route_confidence
