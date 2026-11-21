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
        # state["transcript"] is the history BEFORE this turn.
        # Ensure the last user query appears even if the widget didn't include it.
        raw = state.get("transcript", "")
        last_user_line = f"User: {state['query']}\n"
        if last_user_line not in raw:
            raw = raw + last_user_line
        full_transcript = raw
        # Cap at last 3000 chars so Slack blocks don't overflow
        truncated = full_transcript[-3000:] if len(full_transcript) > 3000 else full_transcript

        payload: EscalationPayload = {
            "summary": f"User escalated from {state['corpus_id']} corpus.",
            "transcript": truncated,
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
