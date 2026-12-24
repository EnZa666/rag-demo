"""escalate node — terminal node that fires the escalation handler."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Callable

from src.agent.state import AgentState
from src.config import AppConfig
from src.escalation.types import EscalationPayload

logger = logging.getLogger(__name__)

# The webhook is one-way, so don't promise a reply in the chat.
_ESCALATION_CONFIRMATION = (
    "Your request and this conversation have been sent to our support team. "
    "No reply will appear in this chat."
)
# Must not contain the refusal's offer ("connect you with a support agent"):
# route_intent would read a following "ok" as accepting it.
_ESCALATION_FAILED = (
    "Sorry, your request could not be sent, so nobody has been told about it. "
    "To try again, ask to speak to a person."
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
            sent = bool(escalation_handler.send(payload)["success"])  # type: ignore[attr-defined]
            if not sent:
                logger.error(
                    "Escalation failed: request_id=%s handler reported no success",
                    state["request_id"],
                )
        except Exception as exc:
            # Log it and tell the user, but don't fail the turn.
            logger.error("Escalation failed: request_id=%s %s", state["request_id"], exc)
            sent = False

        answer = _ESCALATION_CONFIRMATION if sent else _ESCALATION_FAILED
        turn = f"User: {state['query']}\nAssistant: {answer}\n"
        return {
            "escalation_flag": sent,
            "answer": answer,
            "citations": [],
            "transcript": state["transcript"] + turn,
        }

    return escalate
