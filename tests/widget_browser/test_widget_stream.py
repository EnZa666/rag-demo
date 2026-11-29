"""Streamed turns in the widget (PER-51, part of PER-47 AC-8).

The widget sends `stream: true`; the server answers with progress events and
then one `final` message. The thinking bubble shows "Searching documents…" and
then "Writing answer…"; `final` (or a message with no `type`) is the answer.

The socket is a scripted `page.route_web_socket` fake: each test sends the
server's messages one by one and checks the page in between. The widget's own
modules, React, marked, DOMPurify and sessionStorage are never stubbed.
"""
from __future__ import annotations

import json
import re
from typing import Any

from widget_helpers import shadow_eval, wait_for_widget

QUESTION = "What is the refund policy?"
RETRIEVING = {"type": "status", "stage": "retrieving"}
GENERATING = {"type": "status", "stage": "generating"}
FINAL = {
    "type": "final",
    "answer": "Annual plans can be refunded within **30 days**.",
    "citations": ["refund_policy.md — Annual subscriptions"],
    "refusal": False,
    "escalated": False,
    "request_id": "r1",
}
ERROR_ANSWER = "Sorry, something went wrong. Please try again."

INPUT = "#rag-widget-root .text-input"


class ScriptedApi:
    """Stubbed token endpoint and chat socket. Nothing is sent back until the
    test calls `send()`, so the page can be checked after every message."""

    def __init__(self, page: Any) -> None:
        self.sockets: list[Any] = []
        self.sent: list[dict[str, Any]] = []
        page.route("**/auth/session", lambda r: r.fulfill(
            status=200, content_type="application/json",
            body=json.dumps({"token": "t", "expires_at": 0})))
        page.route_web_socket(re.compile(r"/ws/"), self._socket)

    def _socket(self, ws: Any) -> None:
        self.sockets.append(ws)
        ws.on_message(lambda message: self.sent.append(json.loads(message)))

    def send(self, page: Any, message: dict[str, Any]) -> None:
        self.sockets[-1].send(json.dumps(message))
        page.wait_for_timeout(50)  # let the page handle it


def start(page: Any, server_url: str) -> ScriptedApi:
    api = ScriptedApi(page)
    page.goto(server_url + "/")
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    page.wait_for_function(
        "() => document.getElementById('rag-widget-root').shadowRoot"
        ".querySelector('.status').textContent === 'Connected'"
    )
    return api


def ask(page: Any, api: ScriptedApi, question: str = QUESTION) -> None:
    before = len(api.sent)
    page.locator(INPUT).fill(question)
    page.locator(INPUT).press("Enter")
    for _ in range(50):
        if len(api.sent) > before:
            return
        page.wait_for_timeout(20)
    raise AssertionError("the question was never sent")


def thinking_text(page: Any) -> str | None:
    return shadow_eval(page, "s.querySelector('.bubble.thinking')?.textContent ?? null")


def assistant_bubbles(page: Any) -> list[str]:
    """Text of every assistant bubble after the greeting, thinking bubble excluded."""
    return shadow_eval(
        page,
        "[...s.querySelectorAll('.message.assistant .bubble:not(.thinking)')].slice(1)"
        ".map(b => b.textContent.trim())",
    )


def stored_messages(page: Any) -> list[dict[str, Any]]:
    return json.loads(page.evaluate("() => sessionStorage.getItem('rag_widget.messages')") or "[]")


def input_disabled(page: Any) -> bool:
    return page.locator(INPUT).is_disabled()


def test_streamed_turn_shows_progress_then_final(page, server_url):
    api = start(page, server_url)
    ask(page, api)
    assert api.sent == [{
        "query": QUESTION, "corpus_id": "customer_support",
        "transcript": f"User: {QUESTION}\n", "stream": True,
    }]
    assert thinking_text(page) == "Thinking"

    api.send(page, RETRIEVING)
    assert thinking_text(page) == "Searching documents…"
    assert input_disabled(page), "a progress event does not end the turn"

    api.send(page, GENERATING)
    assert thinking_text(page) == "Writing answer…"
    assert assistant_bubbles(page) == []
    assert input_disabled(page)

    api.send(page, FINAL)
    assert thinking_text(page) is None
    assert assistant_bubbles(page) == ["Annual plans can be refunded within 30 days."]
    assert shadow_eval(page, "s.querySelectorAll('.message.assistant .bubble strong').length") == 1
    assert shadow_eval(page, "[...s.querySelectorAll('.citation-chip')].map(c => c.textContent)") == [
        "refund_policy.md — Annual subscriptions"
    ]
    assert not input_disabled(page)

    # Only the final answer is stored: no progress text.
    messages = stored_messages(page)
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[1]["content"] == FINAL["answer"]
    assert "Searching" not in json.dumps(messages) and "Writing answer" not in json.dumps(messages)
    transcript = page.evaluate("() => sessionStorage.getItem('rag_widget.transcript')")
    assert transcript == f"User: {QUESTION}\nAssistant: {FINAL['answer']}\n"


def test_next_turn_starts_with_thinking_again(page, server_url):
    api = start(page, server_url)
    ask(page, api)
    api.send(page, RETRIEVING)
    api.send(page, GENERATING)
    api.send(page, FINAL)
    ask(page, api, "And monthly plans?")
    assert thinking_text(page) == "Thinking"


def test_message_without_type_renders_as_the_answer(page, server_url):
    api = start(page, server_url)
    ask(page, api)
    api.send(page, RETRIEVING)
    untyped = {k: v for k, v in FINAL.items() if k not in ("type", "request_id")}
    api.send(page, untyped)
    assert thinking_text(page) is None
    assert assistant_bubbles(page) == ["Annual plans can be refunded within 30 days."]
    assert not input_disabled(page)
    assert stored_messages(page)[-1]["content"] == FINAL["answer"]


def test_relevance_refusal_shows_searching_then_refusal(page, server_url):
    api = start(page, server_url)
    ask(page, api)
    api.send(page, RETRIEVING)
    assert thinking_text(page) == "Searching documents…"
    refusal = "I don't have a confident answer for that based on the available documents."
    api.send(page, {**FINAL, "answer": refusal, "citations": [], "refusal": True})
    assert thinking_text(page) is None
    assert assistant_bubbles(page) == [refusal]
    assert shadow_eval(page, "s.querySelectorAll('.bubble.refusal').length") == 1


def test_error_final_replaces_the_thinking_bubble(page, server_url):
    api = start(page, server_url)
    ask(page, api)
    api.send(page, RETRIEVING)
    api.send(page, GENERATING)
    api.send(page, {"type": "final", "answer": ERROR_ANSWER, "citations": [], "refusal": False,
                    "escalated": False, "request_id": ""})
    assert thinking_text(page) is None
    assert assistant_bubbles(page) == [ERROR_ANSWER]
    assert not input_disabled(page)


def test_close_mid_stream_removes_the_bubble_and_returns_the_question(page, server_url):
    api = start(page, server_url)
    ask(page, api)
    api.send(page, RETRIEVING)
    api.send(page, GENERATING)
    api.sockets[-1].close(code=4000, reason="gone")
    page.wait_for_function(
        "() => !document.getElementById('rag-widget-root').shadowRoot.querySelector('.bubble.thinking')"
    )
    assert assistant_bubbles(page) == []
    assert page.locator(INPUT).input_value() == QUESTION
    assert [m["role"] for m in stored_messages(page)] == ["user"]
