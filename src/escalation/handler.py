"""Escalation handler factory."""
from __future__ import annotations

from typing import Protocol

from src.config import AppConfig
from src.escalation.types import EscalationPayload, EscalationResult


class EscalationHandler(Protocol):
    def send(self, payload: EscalationPayload) -> EscalationResult: ...


def build_escalation_handler(config: AppConfig) -> EscalationHandler:
    if config.escalation.backend == "stub":
        from .stub_handler import StubEscalationHandler
        return StubEscalationHandler()
    if config.escalation.backend == "slack":
        from .slack_handler import SlackEscalationHandler
        return SlackEscalationHandler(webhook_url=config.slack_webhook_url)
    raise ValueError(f"Unknown escalation backend: {config.escalation.backend!r}")
