"""Stub escalation handler — logs to stdout, no network calls.

Used for local development and unit tests.
"""
from __future__ import annotations

import json
import logging
import uuid

from src.escalation.types import EscalationPayload, EscalationResult

logger = logging.getLogger(__name__)


class StubEscalationHandler:
    def send(self, payload: EscalationPayload) -> EscalationResult:
        logger.info("STUB ESCALATION: %s", json.dumps(payload, indent=2))
        return EscalationResult(
            success=True,
            destination="stub",
            message_id=f"stub-{uuid.uuid4()}",
        )
