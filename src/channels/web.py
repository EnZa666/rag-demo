"""WebSocket / HTTP channel adapter for the web widget."""
from __future__ import annotations

from .base import AgentInput


class WebChannelAdapter:
    def __init__(self, session_id: str) -> None:
        self._session_id = session_id

    def normalise(self, raw_input: dict) -> AgentInput:  # type: ignore[override]
        return AgentInput(
            query=raw_input.get("query", ""),
            session_id=self._session_id,
            channel_id="web",
            corpus_id=raw_input.get("corpus_id", "customer_support"),
            raw_transcript=raw_input.get("transcript", ""),
        )
