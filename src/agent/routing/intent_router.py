"""intent_router — entry-point conditional edge.

Checks for explicit escalation intent before retrieval so the user can
accept the offer in a refusal response without being refused again.
"""
from __future__ import annotations

import re

from src.agent.state import AgentState

_STRONG_ESCALATION = re.compile(
    r"\b("
    r"connect me"
    r"|human agent"
    r"|support agent"
    r"|representative"
    r"|speak to (a |an )?(human|agent|person|representative)"
    r"|talk to (a |an )?(human|agent|person|representative)"
    r"|talk to .{1,25} directly"       # ← catches "talk to HR directly"
    r"|speak to .{1,25} directly"
    r"|sensitive matter"               # ← strong intent signal regardless of target
    r")\b",
    re.IGNORECASE,
)


def route_intent(state: AgentState) -> str:
    """Return 'escalate' if the query is an explicit escalation request, else 'retrieve'."""
    query = state.get("query", "").strip()

    # Short affirmative replies only make sense as escalation if the previous
    # turn offered to connect with an agent (check transcript).
    short_affirmative = re.fullmatch(r"(yes|yeah|yep|sure|please|ok|okay|connect me?)\.?", query, re.IGNORECASE)
    transcript = state.get("transcript", "")
    prior_refusal = "connect you with a support agent" in transcript
    if short_affirmative and prior_refusal:
        return "escalate"

    if _STRONG_ESCALATION.search(query):
        return "escalate"

    return "retrieve"
