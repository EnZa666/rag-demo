"""Reconnect behaviour of static/widget.js (PER-11), run in Node with fake
timers, fetch and WebSocket by tests/widget_harness.js.

Covers: a token is fetched before every connect and sent as a subprotocol,
never in the URL; a message closed with 4401 is resent exactly once; other
closes never resend (no double answers); and reconnect loops back off enough to
stay under the POST /auth/session limit (10/min per IP).
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

HARNESS = Path(__file__).with_name("widget_harness.js")
NODE = shutil.which("node")

SCENARIOS = [
    "token_requested_before_connect",
    "resends_once_after_4401",
    "other_close_does_not_resend",
    "handshake_failure_after_4401_keeps_message",
    "submit_while_pending_is_ignored",
    "failing_handshakes_stay_under_token_limit",
    "rate_limited_token_requests_back_off",
    "repeated_4401_backs_off",
    "stable_connection_resets_backoff",
]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_widget_reconnect(scenario):
    result = subprocess.run(
        [NODE, str(HARNESS), scenario], capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == f"ok {scenario}"
