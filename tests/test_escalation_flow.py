"""Escalation routing (route_intent) and the escalate node's reply."""
from __future__ import annotations

import logging
from unittest.mock import MagicMock

import pytest

from src.agent.nodes.escalate import (
    _ESCALATION_CONFIRMATION,
    _ESCALATION_FAILED,
    make_escalate_node,
)
from src.agent.nodes.refuse import _REFUSAL_MESSAGE
from src.agent.routing.intent_router import route_intent

OFFER = f"User: What is the moon made of?\nAssistant: {_REFUSAL_MESSAGE}\n"
LATER = OFFER + "User: How much leave do I get?\nAssistant: Do you work part-time?\n"


def _route(query: str, transcript: str = "") -> str:
    return route_intent({"query": query, "transcript": transcript})


@pytest.mark.parametrize("query", [
    # The three escalation cases of data/eval/eval_dataset_v3.json.
    "I need to speak to a human representative about my account.",
    "Please connect me with a support agent immediately.",
    "I need to talk to HR directly about a sensitive matter.",
    "I want to speak to a human",
    "Can I speak with someone?",
    "Could you transfer me to a real person, please?",
    "How do I talk to a person?",
    "I'd like a human agent",
    "I\u2019d like to talk to HR directly",
    "Is there someone I can talk to?",
    "Human agent please",
    "I need a customer service representative",
    "I need a person to help me",
    "Get me a human!",
    "representative",
    "connect me",
    "When do you open? I want to speak to a human.",
])
def test_requests_for_a_human_escalate(query):
    assert _route(query) == "escalate"


@pytest.mark.parametrize("query", [
    "What commission does a sales representative get?",
    "How do I report a sensitive matter?",
    "What are the support agent hours?",
    "Who is the human agent of record?",
    "Can I talk to my manager directly about pay?",
    "When should I talk to someone about a security incident?",
    "Can you connect me to the VPN?",
    "I need a person's approval to buy software",
    "I need an agent license for my team",
    "I want a person added to my workspace",
    "I don't want to talk to a person",
    "Does the Pro plan include a support representative?",
])
def test_ordinary_questions_do_not_escalate(query):
    assert _route(query) == "retrieve"


@pytest.mark.parametrize("reply", [
    "yes", "Yes.", "yes!", "yes please", "Yes, please", "ok", "sure", "please", "connect me",
])
def test_accepting_the_offer_escalates(reply):
    assert _route(reply, OFFER) == "escalate"
    # The widget adds the current question to the transcript it sends.
    assert _route(reply, OFFER + f"User: {reply}\n") == "escalate"


@pytest.mark.parametrize("reply", ["yes", "ok", "yes please"])
def test_yes_to_a_later_question_does_not_escalate(reply):
    assert _route(reply, LATER) == "retrieve"
    assert _route(reply, LATER + f"User: {reply}\n") == "retrieve"
    assert _route(reply) == "retrieve"


@pytest.mark.parametrize("message", [_ESCALATION_CONFIRMATION, _ESCALATION_FAILED])
def test_ok_after_an_escalation_reply_does_not_escalate_again(message):
    assert _route("ok", OFFER + f"User: yes\nAssistant: {message}\n") == "retrieve"


STATE = {
    "query": "I want a human", "transcript": "", "session_id": "s",
    "corpus_id": "hr_portal", "request_id": "req-1",
}


def test_sent_escalation_is_confirmed():
    handler = MagicMock()
    handler.send.return_value = {"success": True, "destination": "slack", "message_id": "m"}
    out = make_escalate_node(None, handler)(STATE)
    assert out["escalation_flag"] is True
    assert out["answer"] == _ESCALATION_CONFIRMATION


@pytest.mark.parametrize("send", [
    {"side_effect": RuntimeError("Slack is down")},
    {"return_value": {"success": False, "destination": "slack", "message_id": ""}},
], ids=["raises", "reports-failure"])
def test_failed_escalation_is_reported_and_logged(send, caplog):
    handler = MagicMock()
    handler.send.configure_mock(**send)
    with caplog.at_level(logging.ERROR):
        out = make_escalate_node(None, handler)(STATE)
    assert out["escalation_flag"] is False
    assert out["answer"] == _ESCALATION_FAILED
    assert _ESCALATION_FAILED in out["transcript"]
    assert "req-1" in caplog.text
