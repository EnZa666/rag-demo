"""Streamed /ws turns (PER-51): progress events, then one typed `final`.

Everything runs through the real FastAPI app and the real compiled graph
(`build_graph` with an in-memory checkpointer). Only the chat model and the
vector store are fake; `ainvoke_graph` and `astream` are not patched.
"""
from __future__ import annotations

import json
import logging
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from src.agent.graph import build_graph
from src.agent.nodes.escalate import _ESCALATION_CONFIRMATION
from src.agent.nodes.refuse import _REFUSAL_MESSAGE
from src.api import app as app_module
from src.escalation.stub_handler import StubEscalationHandler
from tests.conftest import CHAT_API_KEY

ANSWER = "You can return products within 30 days of purchase."
REPLY = f"{ANSWER}\nSources: [Returns Policy — Returns]"
QUESTION = {"query": "What is the return policy?", "corpus_id": "customer_support", "transcript": ""}
STREAMED = {**QUESTION, "stream": True}
ESCALATE = {**STREAMED, "query": "I want to speak to a human"}
SUBPROTOCOLS = ["bearer", CHAT_API_KEY]

RETRIEVING = {"type": "status", "stage": "retrieving"}
GENERATING = {"type": "status", "stage": "generating"}


def _vector_store(score: float) -> MagicMock:
    store = MagicMock()
    store.similarity_search_with_relevance_scores = MagicMock(return_value=[
        (
            MagicMock(
                page_content="Our return policy allows returns within 30 days of purchase.",
                metadata={"doc_id": "Returns Policy", "section_title": "Returns", "source_filename": "returns.md"},
            ),
            score,
        )
    ])
    return store


def _fake_llm(*replies: str) -> GenericFakeChatModel:
    return GenericFakeChatModel(messages=iter([AIMessage(content=r) for r in replies]))


@pytest.fixture
def make_client(app_config):
    """A TestClient whose app holds a real compiled graph over the given fakes."""

    def build(llm, score: float = 0.92) -> TestClient:
        graph = build_graph(
            app_config, llm, _vector_store(score), StubEscalationHandler(), checkpointer=InMemorySaver()
        )
        app_module._app_state.clear()
        app_module._app_state.update(config=app_config, vector_store=MagicMock(), graph=graph)
        app_module.limiter.reset()
        return TestClient(app_module.app)

    yield build
    app_module._app_state.clear()
    app_module.limiter.reset()


def _turn(ws) -> list[dict]:
    """Every message of one streamed turn, up to and including `final`."""
    messages = []
    while True:
        message = ws.receive_json()
        messages.append(message)
        if message.get("type") == "final":
            return messages


def _final(answer: str, citations: list[str], refusal: bool = False, escalated: bool = False) -> dict:
    return {"type": "final", "answer": answer, "citations": citations, "refusal": refusal, "escalated": escalated}


def _without_request_id(message: dict) -> dict:
    request_id = message.pop("request_id")
    assert isinstance(request_id, str) and request_id
    return message


def test_streamed_sourced_answer_sends_progress_then_final(make_client):
    client = make_client(_fake_llm(REPLY))
    with client.websocket_connect("/ws/s1", subprotocols=SUBPROTOCOLS) as ws:
        ws.send_json(STREAMED)
        messages = _turn(ws)
    assert messages[:2] == [RETRIEVING, GENERATING]
    assert len(messages) == 3
    assert _without_request_id(messages[2]) == _final(ANSWER, ["Returns Policy — Returns"])


def test_streamed_escalation_sends_only_final(make_client):
    client = make_client(_fake_llm())
    with client.websocket_connect("/ws/s1", subprotocols=SUBPROTOCOLS) as ws:
        ws.send_json(ESCALATE)
        messages = _turn(ws)
    assert len(messages) == 1
    assert _without_request_id(messages[0]) == _final(_ESCALATION_CONFIRMATION, [], escalated=True)


def test_streamed_relevance_refusal_sends_retrieving_then_final(make_client):
    client = make_client(_fake_llm(), score=0.1)
    with client.websocket_connect("/ws/s1", subprotocols=SUBPROTOCOLS) as ws:
        ws.send_json(STREAMED)
        messages = _turn(ws)
    assert messages[0] == RETRIEVING
    assert len(messages) == 2
    assert _without_request_id(messages[1]) == _final(_REFUSAL_MESSAGE, [], refusal=True)


def test_streamed_unsourced_answer_ends_in_refusal_final(make_client):
    client = make_client(_fake_llm("I am not sure.\nSources:"))
    with client.websocket_connect("/ws/s1", subprotocols=SUBPROTOCOLS) as ws:
        ws.send_json(STREAMED)
        messages = _turn(ws)
    assert messages[:2] == [RETRIEVING, GENERATING]
    assert _without_request_id(messages[2]) == _final(_REFUSAL_MESSAGE, [], refusal=True)


def test_streamed_graph_error_sends_generic_final_and_socket_stays_open(make_client, caplog):
    detail = "connection to db-host.internal:5432 failed: password=hunter2"
    llm = MagicMock()
    llm.invoke = MagicMock(side_effect=[RuntimeError(detail), AIMessage(content=REPLY)])
    client = make_client(llm)
    with caplog.at_level(logging.ERROR, logger=app_module.logger.name):
        with client.websocket_connect("/ws/s1", subprotocols=SUBPROTOCOLS) as ws:
            ws.send_json(STREAMED)
            failed = _turn(ws)
            ws.send_json(STREAMED)  # the socket stays usable after an error
            after = _turn(ws)
    assert failed == [
        RETRIEVING,
        GENERATING,
        {"type": "final", "answer": app_module.WS_ERROR_ANSWER, "citations": [], "refusal": False,
         "escalated": False, "request_id": ""},
    ]
    for leak in ("hunter2", "db-host", "RuntimeError", "Error:"):
        assert leak not in json.dumps(failed)
    assert after[-1]["answer"] == ANSWER
    records = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(records) == 1 and detail in records[0].getMessage()


@pytest.mark.parametrize("flag", [None, False, "true", 1])
def test_without_stream_true_ws_sends_one_untyped_reply(make_client, flag):
    """AC-6: no `stream: true` → exactly today's single message, no `type`."""
    client = make_client(_fake_llm(REPLY, REPLY))
    question = QUESTION if flag is None else {**QUESTION, "stream": flag}
    with client.websocket_connect("/ws/s1", subprotocols=SUBPROTOCOLS) as ws:
        ws.send_json(question)
        reply = ws.receive_json()
        # The next message is the reply to the next question: nothing else was queued.
        ws.send_json(ESCALATE | {"stream": False})
        second = ws.receive_json()
    assert _without_request_id(reply) == {
        "answer": ANSWER, "citations": ["Returns Policy — Returns"], "refusal": False, "escalated": False,
    }
    assert "type" not in second and second["escalated"] is True


def test_post_chat_unchanged_through_real_graph(make_client):
    client = make_client(_fake_llm(REPLY))
    resp = client.post(
        "/chat", json={**QUESTION, "stream": True}, headers={"Authorization": f"Bearer {CHAT_API_KEY}"}
    )
    assert resp.status_code == 200
    assert _without_request_id(resp.json()) == {
        "answer": ANSWER, "citations": ["Returns Policy — Returns"], "refusal": False, "escalated": False,
    }
