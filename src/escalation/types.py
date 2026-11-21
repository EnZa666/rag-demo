"""Shared types for all escalation modules."""
from __future__ import annotations

from typing import TypedDict


class EscalationPayload(TypedDict):
    summary: str
    transcript: str
    query: str
    session_id: str
    corpus_id: str
    timestamp: str   # ISO 8601


class EscalationResult(TypedDict):
    success: bool
    destination: str
    message_id: str


class EscalationError(Exception):
    """Raised by escalation handlers when the downstream call fails."""

    def __init__(self, destination: str, reason: str) -> None:
        super().__init__(f"Escalation to {destination!r} failed: {reason}")
        self.destination = destination
        self.reason = reason
