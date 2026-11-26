import pytest
from unittest.mock import MagicMock, patch

from src.escalation.stub_handler import StubEscalationHandler
from src.escalation.types import EscalationPayload


def _payload() -> EscalationPayload:
    # Same keys as the payload built by src/agent/nodes/escalate.py.
    return EscalationPayload(
        summary="User escalated from customer_support corpus.",
        transcript="User: I need help.\nAssistant: I'll connect you.",
        query="I need to speak to a human.",
        session_id="sess-1",
        corpus_id="customer_support",
        timestamp="2026-01-01T00:00:00+00:00",
    )


def test_stub_handler_returns_success():
    handler = StubEscalationHandler()
    result = handler.send(_payload())
    assert result["success"] is True


def test_stub_handler_destination():
    handler = StubEscalationHandler()
    result = handler.send(_payload())
    assert result["destination"] == "stub"


def test_stub_handler_message_id_unique():
    handler = StubEscalationHandler()
    r1 = handler.send(_payload())
    r2 = handler.send(_payload())
    assert r1["message_id"] != r2["message_id"]


def test_slack_handler_raises_on_http_error():
    from src.escalation.slack_handler import SlackEscalationHandler
    from src.escalation.types import EscalationError

    handler = SlackEscalationHandler(webhook_url="https://hooks.slack.com/test")
    with patch("httpx.post") as mock_post:
        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_response.text = "Internal Server Error"
        mock_post.return_value = mock_response

        with pytest.raises(EscalationError) as exc_info:
            handler.send(_payload())

    mock_post.assert_called_once()
    assert mock_post.call_args.args[0] == "https://hooks.slack.com/test"
    assert exc_info.value.destination == "slack"
    assert "HTTP 500" in exc_info.value.reason
