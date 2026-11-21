import pytest
from unittest.mock import MagicMock, patch

from src.escalation.stub_handler import StubEscalationHandler
from src.escalation.types import EscalationPayload


def _payload() -> EscalationPayload:
    return EscalationPayload(
        session_id="sess-1",
        request_id="req-1",
        query="I need to speak to a human.",
        transcript="User: I need help.\nAssistant: I'll connect you.",
        corpus_id="customer_support",
        channel_id="web",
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

        with pytest.raises(EscalationError):
            handler.send(_payload())
