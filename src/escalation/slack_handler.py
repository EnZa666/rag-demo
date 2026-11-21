"""Slack escalation handler — posts to an Incoming Webhook."""
from __future__ import annotations

import httpx

from src.escalation.types import EscalationError, EscalationPayload, EscalationResult


class SlackEscalationHandler:
    def __init__(self, webhook_url: str) -> None:
        if not webhook_url:
            raise ValueError("SLACK_WEBHOOK_URL is required for the slack escalation backend.")
        self._url = webhook_url

    def send(self, payload: EscalationPayload) -> EscalationResult:
        blocks = [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Escalation Request* — {payload['corpus_id']}",
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Summary:* {payload['summary']}\n"
                            f"*Query:* {payload['query']}\n"
                            f"*Session:* `{payload['session_id']}`\n"
                            f"*Time:* {payload['timestamp']}",
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Transcript:*\n```{payload['transcript'][:2000]}```",
                },
            },
        ]

        resp = httpx.post(self._url, json={"blocks": blocks}, timeout=10.0)
        if resp.status_code != 200:
            raise EscalationError(
                destination="slack",
                reason=f"HTTP {resp.status_code}: {resp.text}",
            )

        return EscalationResult(
            success=True,
            destination="slack",
            message_id=resp.headers.get("x-slack-req-id", "unknown"),
        )
