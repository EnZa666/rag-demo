"""refuse node — terminal node for low-confidence answers."""
from __future__ import annotations

from src.agent.state import AgentState

_REFUSAL_MESSAGE = (
    "I don't have a confident answer for that based on the available documents. "
    "Would you like me to connect you with a support agent?"
)


def refuse_node(state: AgentState) -> dict:
    turn = f"User: {state['query']}\nAssistant: {_REFUSAL_MESSAGE}\n"
    return {
        "refusal_triggered": True,
        "answer": _REFUSAL_MESSAGE,
        "citations": [],
        "transcript": state["transcript"] + turn,
    }
