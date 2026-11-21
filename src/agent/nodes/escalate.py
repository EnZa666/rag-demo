"""escalate node — terminal node that fires the escalation handler."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from src.agent.state import AgentState
from src.config import AppConfig
from src.escalation.types import EscalationPayload

_ESCALATION_CONFIRMATION = (
    "Your request has been escalated — a support agent will follow up with you shortly."
)


def make_escalate_node(
    app_config: AppConfig,
    escalation_handler: object,  # EscalationHandler protocol
) -> Callable[[AgentState], dict]:
    def escalate(state: AgentState) -> dict:
        payload: EscalationPayload = {
            "summary": f"User escalated from {state['corpus_id']} corpus.",
            "transcript": state["transcript"],
            "query": state["query"],
            "session_id": state["session_id"],
            "corpus_id": state["corpus_id"],
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
        try:
            escalation_handler.send(payload)  # type: ignore[attr-defined]
        except Exception as exc:
            # Log but don't fail the user turn
            import logging
            logging.getLogger(__name__).error("Escalation failed: %s", exc)

        turn = f"User: {state['query']}\nAssistant: {_ESCALATION_CONFIRMATION}\n"
        return {
            "escalation_flag": True,
            "answer": _ESCALATION_CONFIRMATION,
            "citations": [],
            "transcript": state["transcript"] + turn,
        }

    return escalate
