"""Email channel adapter stub — used for Loom simulation only.

Not mounted in the FastAPI app. In production, this adapter would receive
messages from an email provider webhook (e.g., SendGrid Inbound Parse).
"""
from __future__ import annotations

import uuid

from .base import AgentInput


class EmailChannelAdapter:
    def normalise(self, raw_input: dict) -> AgentInput:  # type: ignore[override]
        return AgentInput(
            query=raw_input.get("body", ""),
            session_id=raw_input.get("session_id", str(uuid.uuid4())),
            channel_id="email",
            corpus_id=raw_input.get("corpus_id", "customer_support"),
            raw_transcript=raw_input.get("transcript", ""),
        )
