"""POST /chat/stream (PER-60): the /ws streamed turn as Server-Sent Events over one HTTP response.

Everything runs through the real FastAPI app, the real auth dependency, the
real rate limiter and the real compiled graph (`build_graph` with an
in-memory checkpointer). Only the chat model and the vector store are fake;
`astream_graph` and `ainvoke_graph` are not patched.
"""
from __future__ import annotations

import json
import logging
from dataclasses import replace
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk
from langgraph.checkpoint.memory import InMemorySaver

from src.agent.graph import build_graph
from src.agent.nodes.escalate import _ESCALATION_CONFIRMATION, _ESCALATION_FAILED
from src.agent.nodes.generate import _parse_response
from src.agent.nodes.refuse import _REFUSAL_MESSAGE
from src.api import app as app_module
from src.escalation.stub_handler import StubEscalationHandler
from tests.conftest import CHAT_API_KEY

ANSWER = "You can return products within 30 days of purchase."
REPLY = f"{ANSWER}\nSources: [Returns Policy — Returns]"
SID = "widget-session-1"
QUESTION = {"query": "What is the return policy?", "corpus_id": "customer_support", "transcript": ""}
ESCALATE = {**QUESTION, "query": "I want to speak to a human"}
AUTH = {"Authorization": f"Bearer {CHAT_API_KEY}"}

RETRIEVING = {"type": "status", "stage": "retrieving"}
GENERATING = {"type": "status", "stage": "generating"}
GENERIC_FINAL = {"type": "final", "answer": app_module.CHAT_ERROR_ANSWER, "citations": [],
                 "refusal": False, "escalated": False, "request_id": ""}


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
    `calls` counts model calls; `sent` counts the chunks handed out, so a test
    can see the stream was closed before its end.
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


class _Fakes:
    """The client plus the fakes behind it, so a test can see whether a graph ran."""

    def __init__(self, client: TestClient, store: MagicMock):
        self.client = client
        self.store = store

    @property
    def graph_runs(self) -> int:
        return self.store.similarity_search_with_relevance_scores.call_count


@pytest.fixture
def make_client(app_config):
    """A TestClient whose app holds a real compiled graph over the given fakes."""

    def build(llm, score: float = 0.92, requests_per_minute: int | None = None) -> _Fakes:
        config = app_config
        if requests_per_minute is not None:
            config = replace(config, rate_limit=replace(config.rate_limit, requests_per_minute=requests_per_minute))
        store = _vector_store(score)
        graph = build_graph(config, llm, store, StubEscalationHandler(), checkpointer=InMemorySaver())
        app_module._app_state.clear()
        app_module._app_state.update(config=config, vector_store=MagicMock(), graph=graph)
        app_module.limiter.reset()
        return _Fakes(TestClient(app_module.app), store)

    yield build
    app_module._app_state.clear()
    app_module.limiter.reset()


def _parse_sse(body: str) -> list[dict]:
    """Events of an SSE body. Each must be exactly one `data: <json>` line and a blank line."""
    assert body.endswith("\n\n"), repr(body[-40:])
    events = []
    for block in body[:-2].split("\n\n"):
        assert "\n" not in block, f"one line per event: {block!r}"
        assert block.startswith("data: "), f"only data lines: {block!r}"
        events.append(json.loads(block[len("data: "):]))
    return events


def _stream(fakes: _Fakes, question: dict = QUESTION, headers: dict | None = None) -> list[dict]:
    """POST /chat/stream, check the success response, and return its events."""
    resp = fakes.client.post("/chat/stream", json=question, headers=AUTH if headers is None else headers)
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].split(";")[0] == "text/event-stream"
    events = _parse_sse(resp.text)
    assert [e.get("type") for e in events].count("final") == 1
    assert events[-1]["type"] == "final", "the body ends right after final"
    return events


def _final(answer: str, citations: list[str], refusal: bool = False, escalated: bool = False) -> dict:
    return {"type": "final", "answer": answer, "citations": citations, "refusal": refusal, "escalated": escalated}


def _without_request_id(message: dict) -> dict:
    message = dict(message)
    request_id = message.pop("request_id")
    assert isinstance(request_id, str) and request_id
    return message


def _types(messages: list[dict]) -> list[str]:
    return [m["type"] if m["type"] != "status" else m["stage"] for m in messages]


# ── AC-1: the stream contract ─────────────────────────────────────────────────

def test_sources_first_answer_streams_statuses_sources_tokens_then_final(make_client):
    """AC-1: statuses, one `sources`, tokens, then `final`; tokens join to the answer."""
    fakes = make_client(_ChunkedChatModel(replies=[SOURCES_FIRST_CHUNKS]))
    messages = _stream(fakes)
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


def test_success_response_headers(make_client):
    fakes = make_client(_fake_llm(REPLY))
    resp = fakes.client.post("/chat/stream", json=QUESTION, headers=AUTH)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["cache-control"] == "no-store"
    assert resp.headers["x-accel-buffering"] == "no"


def test_chat_stream_final_matches_post_chat(make_client):
    """The `final` of a stream is the same answer POST /chat gives for the same reply."""
    fakes = make_client(_ChunkedChatModel(replies=[SOURCES_FIRST_CHUNKS, SOURCES_FIRST_CHUNKS]))
    streamed = _without_request_id(_stream(fakes)[-1])
    resp = fakes.client.post("/chat", json=QUESTION, headers=AUTH)
    assert resp.status_code == 200
    assert {"type": "final", **_without_request_id(resp.json())} == streamed


# ── AC-2: every streamed /ws case, over POST /chat/stream ─────────────────────

def test_sourced_answer_sends_progress_then_final(make_client):
    messages = _stream(make_client(_fake_llm(REPLY)))
    assert messages[:2] == [RETRIEVING, GENERATING]
    assert len(messages) == 3
    assert _without_request_id(messages[2]) == _final(ANSWER, ["Returns Policy — Returns"])


def test_escalation_sends_only_final(make_client):
    messages = _stream(make_client(_fake_llm()), ESCALATE)
    assert len(messages) == 1
    assert _without_request_id(messages[0]) == _final(_ESCALATION_CONFIRMATION, [], escalated=True)


def test_failed_escalation_tells_the_visitor(make_client, monkeypatch):
    def fail(self, payload):
        raise RuntimeError("Slack is down")

    monkeypatch.setattr(StubEscalationHandler, "send", fail)
    messages = _stream(make_client(_fake_llm()), ESCALATE)
    assert len(messages) == 1
    assert _without_request_id(messages[0]) == _final(_ESCALATION_FAILED, [], escalated=False)


def test_relevance_refusal_sends_retrieving_then_final(make_client):
    messages = _stream(make_client(_fake_llm(), score=0.1))
    assert messages[0] == RETRIEVING
    assert len(messages) == 2
    assert _without_request_id(messages[1]) == _final(_REFUSAL_MESSAGE, [], refusal=True)


def test_unsourced_answer_ends_in_refusal_final(make_client):
    messages = _stream(make_client(_fake_llm("I am not sure.\nSources:")))
    assert messages[:2] == [RETRIEVING, GENERATING]
    assert _without_request_id(messages[2]) == _final(_REFUSAL_MESSAGE, [], refusal=True)


def test_empty_sources_refuses_and_closes_the_model_stream(make_client):
    """No `sources`, no `token`, a refusal `final`, and the model stream stops early."""
    chunks = ["Sour", "ces:", "\n", "\nI could", " not find", " that in", " the documents."]
    llm = _ChunkedChatModel(replies=[chunks])
    messages = _stream(make_client(llm))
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
def test_cited_sources_without_answer_sends_no_sources(make_client, chunks):
    """Citations but no answer text end as a refusal, so no chips are sent first."""
    messages = _stream(make_client(_ChunkedChatModel(replies=[chunks])))
    assert _types(messages) == ["retrieving", "generating", "final"]
    assert _without_request_id(messages[-1]) == _final(_REFUSAL_MESSAGE, [], refusal=True)


def test_sources_last_reply_sends_no_tokens(make_client):
    """Sources written last → fallback: no tokens, `final` equals the full-reply parse."""
    chunks = ["You can return", " products within", " 30 days.\nSour", "ces: [Returns Policy", " — Returns]"]
    messages = _stream(make_client(_ChunkedChatModel(replies=[chunks])))
    assert _types(messages) == ["retrieving", "generating", "final"]
    answer, citations = _parse_response("".join(chunks))
    assert _without_request_id(messages[-1]) == _final(answer, citations)
    assert citations == ["Returns Policy — Returns"]


def test_extra_stream_field_in_body_is_ignored(make_client):
    """The widget's old `stream: true` field changes nothing on this route."""
    fakes = make_client(_fake_llm(REPLY, REPLY))
    plain = _stream(fakes)
    flagged = _stream(fakes, {**QUESTION, "stream": True})
    assert [_types(plain), _without_request_id(plain[-1])] == [_types(flagged), _without_request_id(flagged[-1])]


# ── AC-3: graph errors ────────────────────────────────────────────────────────

def test_graph_error_ends_with_generic_final_and_is_logged(make_client, caplog):
    detail = "connection to db-host.internal:5432 failed: password=hunter2"
    llm = _ChunkedChatModel(replies=[[RuntimeError(detail)], [REPLY]])
    fakes = make_client(llm)
    with caplog.at_level(logging.ERROR, logger=app_module.logger.name):
        resp = fakes.client.post("/chat/stream", json=QUESTION, headers=AUTH)
        after = _stream(fakes)  # the next request answers normally
    assert resp.status_code == 200
    failed = _parse_sse(resp.text)
    assert failed == [RETRIEVING, GENERATING, GENERIC_FINAL]
    for leak in ("hunter2", "db-host", "RuntimeError", "Error:"):
        assert leak not in resp.text
    assert after[-1]["answer"] == ANSWER
    records = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(records) == 1 and detail in records[0].getMessage()
    assert records[0].exc_info is not None and records[0].exc_info[0] is RuntimeError


def test_error_after_tokens_ends_with_generic_final(make_client):
    """A model error mid-answer still ends the stream with the generic `final`, status 200."""
    llm = _ChunkedChatModel(replies=[SOURCES_FIRST_CHUNKS[:6] + [RuntimeError("secret-detail")]])
    fakes = make_client(llm)
    resp = fakes.client.post("/chat/stream", json=QUESTION, headers=AUTH)
    assert resp.status_code == 200
    messages = _parse_sse(resp.text)
    assert _types(messages)[:4] == ["retrieving", "generating", "sources", "token"]
    assert messages[-1] == GENERIC_FINAL
    assert "secret-detail" not in resp.text


# ── AC-4: auth before anything runs ───────────────────────────────────────────

def _token(client: TestClient, session_id: str = SID) -> str:
    resp = client.post("/auth/session", json={"session_id": session_id})
    assert resp.status_code == 200, resp.text
    return resp.json()["token"]


def test_session_token_for_its_session_streams(make_client):
    fakes = make_client(_fake_llm(REPLY))
    token = _token(fakes.client)
    messages = _stream(fakes, {**QUESTION, "session_id": SID}, {"Authorization": f"Bearer {token}"})
    assert _without_request_id(messages[-1]) == _final(ANSWER, ["Returns Policy — Returns"])


@pytest.mark.parametrize("case", ["no header", "wrong key", "token for another session"])
def test_bad_credential_gets_401_and_runs_no_graph(make_client, case):
    fakes = make_client(_fake_llm(REPLY))
    token = _token(fakes.client)
    headers, body = {
        "no header": ({}, QUESTION),
        "wrong key": ({"Authorization": "Bearer wrong-key"}, QUESTION),
        "token for another session": (
            {"Authorization": f"Bearer {token}"}, {**QUESTION, "session_id": "widget-session-2"}
        ),
    }[case]
    resp = fakes.client.post("/chat/stream", json=body, headers=headers)
    assert resp.status_code == 401
    assert resp.json() == {"detail": "Not authenticated"}
    assert resp.headers["WWW-Authenticate"] == "Bearer"
    assert fakes.graph_runs == 0


def test_rejected_requests_do_not_use_the_rate_limit(make_client):
    fakes = make_client(_fake_llm(), score=0.1, requests_per_minute=2)
    rejected = [
        fakes.client.post("/chat/stream", json=QUESTION, headers={"Authorization": "Bearer wrong"}).status_code
        for _ in range(5)
    ]
    authed = [fakes.client.post("/chat/stream", json=QUESTION, headers=AUTH).status_code for _ in range(3)]
    assert rejected == [401] * 5
    assert authed == [200, 200, 429]


def test_bad_body_gets_422_and_runs_no_graph(make_client):
    fakes = make_client(_fake_llm(REPLY))
    resp = fakes.client.post("/chat/stream", json={"corpus_id": "customer_support"}, headers=AUTH)
    assert resp.status_code == 422
    assert resp.headers["content-type"].startswith("application/json")
    assert fakes.graph_runs == 0


# ── AC-5: per-IP rate limit ───────────────────────────────────────────────────

def test_21st_request_in_a_minute_gets_429_and_runs_no_graph(make_client, app_config):
    assert app_config.rate_limit.requests_per_minute == 20
    fakes = make_client(_fake_llm(), score=0.1)  # relevance refusal: no model call needed
    codes = [fakes.client.post("/chat/stream", json=QUESTION, headers=AUTH).status_code for _ in range(21)]
    assert codes == [200] * 20 + [429]
    assert fakes.graph_runs == 20


def test_chat_stream_and_chat_have_separate_limits(make_client):
    """Each route has its own `@limiter.limit`, as the spec asks."""
    fakes = make_client(_fake_llm(), score=0.1, requests_per_minute=1)
    assert fakes.client.post("/chat/stream", json=QUESTION, headers=AUTH).status_code == 200
    assert fakes.client.post("/chat/stream", json=QUESTION, headers=AUTH).status_code == 429
    assert fakes.client.post("/chat", json=QUESTION, headers=AUTH).status_code == 200
