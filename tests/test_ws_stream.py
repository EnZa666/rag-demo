"""Streamed /ws turns (PER-51, PER-53): status, sources and token events, then one typed `final`.

Everything runs through the real FastAPI app and the real compiled graph
(`build_graph` with an in-memory checkpointer). Only the chat model and the
vector store are fake; `ainvoke_graph` and `astream` are not patched.
"""
from __future__ import annotations

import json
import logging
from unittest.mock import MagicMock

from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk
from langgraph.checkpoint.memory import InMemorySaver

from src.agent.graph import build_graph
from src.agent.nodes.generate import _parse_response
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


class _ChunkedChatModel(BaseChatModel):
    """Streams each reply in exactly the given chunks (one list per call).

    An exception in a chunk list is raised when the stream reaches it.
    `sent` counts the chunks handed out, so a test can see the stream was
    closed before its end.
    """

    replies: list[list[Any]]
    calls: int = 0
    sent: int = 0

    @property
    def _llm_type(self) -> str:
        return "chunked-fake"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        raise AssertionError("the generate node must read the model with astream")

    async def _astream(self, messages, stop=None, run_manager=None, **kwargs):
        chunks = self.replies[self.calls]
        self.calls += 1
        for chunk in chunks:
            if isinstance(chunk, Exception):
                raise chunk
            self.sent += 1
            yield ChatGenerationChunk(message=AIMessageChunk(content=chunk))


# A sources-first reply whose chunks split "Sources:", the citation and the
# blank line, with a repeated Sources block at the end that must not stream.
FIRST_ANSWER = "You can return products within 30 days.\n\nRefunds take 5 days."
SOURCES_FIRST_CHUNKS = [
    "Sour", "ces: [Returns Policy — Ret", "urns]", "\n", "\nYou can return",
    " products within 30 days.\n", "\nRefunds take 5 days.", "\nSour",
    "ces: [Returns Policy — Returns]",
]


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
    llm = _ChunkedChatModel(replies=[[RuntimeError(detail)], [REPLY]])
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
        {"type": "final", "answer": app_module.CHAT_ERROR_ANSWER, "citations": [], "refusal": False,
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


def _types(messages: list[dict]) -> list[str]:
    return [m["type"] if m["type"] != "status" else m["stage"] for m in messages]


def test_streamed_sources_first_answer_sends_sources_then_tokens(make_client):
    """AC-1: statuses, one `sources`, tokens, then `final`; tokens join to the answer."""
    client = make_client(_ChunkedChatModel(replies=[SOURCES_FIRST_CHUNKS]))
    with client.websocket_connect("/ws/s1", subprotocols=SUBPROTOCOLS) as ws:
        ws.send_json(STREAMED)
        messages = _turn(ws)
    types = _types(messages)
    assert types[:3] == ["retrieving", "generating", "sources"]
    assert types[-1] == "final"
    assert set(types[3:-1]) == {"token"} and len(types[3:-1]) >= 2
    assert messages[2] == {"type": "sources", "citations": ["Returns Policy — Returns"]}
    tokens = [m["text"] for m in messages if m["type"] == "token"]
    assert not any("Sources:" in t for t in tokens)
    final = _without_request_id(messages[-1])
    assert "".join(tokens) == final["answer"] == FIRST_ANSWER
    assert final == _final(FIRST_ANSWER, ["Returns Policy — Returns"])


def test_post_chat_gives_the_same_result_as_a_streamed_turn(make_client):
    """The node returns the parse of the full reply, streamed or not."""
    client = make_client(_ChunkedChatModel(replies=[SOURCES_FIRST_CHUNKS]))
    resp = client.post("/chat", json=QUESTION, headers={"Authorization": f"Bearer {CHAT_API_KEY}"})
    assert resp.status_code == 200
    assert _without_request_id(resp.json()) == {
        "answer": FIRST_ANSWER, "citations": ["Returns Policy — Returns"], "refusal": False, "escalated": False,
    }
    assert _parse_response("".join(SOURCES_FIRST_CHUNKS)) == (FIRST_ANSWER, ["Returns Policy — Returns"])


def test_streamed_empty_sources_refuses_and_closes_the_model_stream(make_client):
    """AC-2: no `sources`, no `token`, a refusal `final`, and the stream stops early."""
    chunks = ["Sour", "ces:", "\n", "\nI could", " not find", " that in", " the documents."]
    llm = _ChunkedChatModel(replies=[chunks])
    client = make_client(llm)
    with client.websocket_connect("/ws/s1", subprotocols=SUBPROTOCOLS) as ws:
        ws.send_json(STREAMED)
        messages = _turn(ws)
    assert messages[:2] == [RETRIEVING, GENERATING]
    assert len(messages) == 3
    assert _without_request_id(messages[2]) == _final(_REFUSAL_MESSAGE, [], refusal=True)
    assert llm.sent < len(chunks)


@pytest.mark.parametrize(
    "chunks",
    [
        ["Sources: [Returns", " Policy — Returns]", "\n", "\n"],
        ["Sources: [Returns Policy — Returns]"],
        ["Sources: [Returns Policy — Returns]\n", "\nSources: [Returns Policy — Returns]"],
    ],
)
def test_streamed_cited_sources_without_answer_sends_no_sources(make_client, chunks):
    """Citations but no answer text end as a refusal, so no chips are sent first."""
    client = make_client(_ChunkedChatModel(replies=[chunks]))
    with client.websocket_connect("/ws/s1", subprotocols=SUBPROTOCOLS) as ws:
        ws.send_json(STREAMED)
        messages = _turn(ws)
    assert _types(messages) == ["retrieving", "generating", "final"]
    assert _without_request_id(messages[-1]) == _final(_REFUSAL_MESSAGE, [], refusal=True)


def test_streamed_sources_last_reply_sends_no_tokens(make_client):
    """AC-3: sources written last → fallback: no tokens, `final` equals today's parse."""
    chunks = ["You can return", " products within", " 30 days.\nSour", "ces: [Returns Policy", " — Returns]"]
    client = make_client(_ChunkedChatModel(replies=[chunks]))
    with client.websocket_connect("/ws/s1", subprotocols=SUBPROTOCOLS) as ws:
        ws.send_json(STREAMED)
        messages = _turn(ws)
    assert _types(messages) == ["retrieving", "generating", "final"]
    answer, citations = _parse_response("".join(chunks))
    assert _without_request_id(messages[-1]) == _final(answer, citations)
    assert citations == ["Returns Policy — Returns"]


def test_streamed_error_after_tokens_sends_generic_final(make_client):
    """J-5: a model error mid-answer still ends the turn with the generic `final`."""
    llm = _ChunkedChatModel(replies=[SOURCES_FIRST_CHUNKS[:6] + [RuntimeError("secret-detail")]])
    client = make_client(llm)
    with client.websocket_connect("/ws/s1", subprotocols=SUBPROTOCOLS) as ws:
        ws.send_json(STREAMED)
        messages = _turn(ws)
    assert _types(messages)[:4] == ["retrieving", "generating", "sources", "token"]
    assert messages[-1] == {"type": "final", "answer": app_module.CHAT_ERROR_ANSWER, "citations": [],
                            "refusal": False, "escalated": False, "request_id": ""}
    assert "secret-detail" not in json.dumps(messages)
