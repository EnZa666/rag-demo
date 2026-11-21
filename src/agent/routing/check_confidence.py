"""check_confidence — split into a node (writes state) and a routing function.

LangGraph conditional edge functions are PURE routing callbacks — they cannot
write to state. So:
  - check_confidence_node  →  add_node  (writes state["confidence"])
  - route_confidence       →  add_conditional_edges  (reads state, returns str)
"""
from __future__ import annotations

from src.agent.state import AgentState


def check_confidence_node(state: AgentState) -> dict:
    """Node: compute and write confidence from retrieved chunk scores."""
    chunks = state.get("retrieved_chunks", [])
    confidence = max(
        (c.get("similarity_score", 0.0) for c in chunks), default=0.0
    )
    return {"confidence": float(confidence)}


def route_confidence(state: AgentState) -> str:
    """Conditional edge: route based on citations presence.

    Returns "uncertain" when citations is empty (the generate node found
    nothing to cite), which routes to refuse.
    Returns "confident" otherwise.

    CUJ 3: escalation is triggered by the user CLICKING the escalation offer
    shown in the refusal response — not automatically from an uncertain answer.
    So uncertain → refuse, not → escalate.
    """
    if not state.get("citations"):
        return "uncertain"
    return "confident"
