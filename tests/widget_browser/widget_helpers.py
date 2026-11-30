"""Shared helpers for the widget browser tests (tests/widget_browser)."""
from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

# Steps of a stream scripted on the test server (conftest.ChatStreamServer),
# besides text chunks (str) and pauses (float, seconds).
END = "<end>"   # write the last chunk: the body ends cleanly
CUT = "<cut>"   # close the connection without it: a network error mid-stream

# A token expiry (unix seconds, 2100-01-01) that no test reaches, so the widget
# never refreshes a stubbed token before sending (PER-62).
TOKEN_EXPIRES_AT = 4_102_444_800

CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "POST",
    "Access-Control-Allow-Headers": "Content-Type, Authorization",
}


def sse(*events: dict[str, Any]) -> str:
    """Server-Sent Events text for `events`, as POST /chat/stream writes them."""
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events)


def shadow_eval(page: Any, expr: str) -> Any:
    """Evaluate `expr` with `s` bound to the widget's shadow root."""
    return page.evaluate(
        f"() => {{ const s = document.getElementById('rag-widget-root').shadowRoot; "
        f"return ({expr}); }}"
    )


def wait_for_widget(page: Any) -> None:
    page.wait_for_function(
        "() => { const h = document.getElementById('rag-widget-root');"
        " return h && h.shadowRoot && h.shadowRoot.querySelector('.launcher'); }"
    )
    # The stylesheet inside the shadow root loads asynchronously.
    page.wait_for_function(
        "() => getComputedStyle(document.getElementById('rag-widget-root')"
        ".shadowRoot.querySelector('.launcher')).borderRadius === '50%'"
    )


class ChatRoutes:
    """Whole `POST /chat/stream` responses through `page.route`.

    `reply(body)` gives the events to answer a request with, or None to hold it
    until the test calls `answer()`, `fail()` or `abort()` (oldest first). Every
    request is recorded with its URL, Authorization header and JSON body. With
    `cors`, the replies allow any origin (an API on another origin that allows
    this site).
    """

    def __init__(
        self,
        page: Any,
        reply: Callable[[dict[str, Any]], list[dict[str, Any]] | None] | None = None,
        *,
        url: str = "**/chat/stream",
        cors: bool = False,
    ) -> None:
        self.page = page
        self.reply = reply
        self.cors = cors
        self.requests: list[dict[str, Any]] = []
        self.held: list[Any] = []
        page.route(url, self._handle)

    @property
    def sent(self) -> list[dict[str, Any]]:
        return [r["body"] for r in self.requests]

    def _handle(self, route: Any) -> None:
        req = route.request
        if req.method == "OPTIONS":
            route.fulfill(status=204, headers=CORS)
            return
        body = json.loads(req.post_data or "{}")
        self.requests.append({
            "url": req.url,
            "authorization": req.all_headers().get("authorization"),
            "body": body,
        })
        events = self.reply(body) if self.reply else None
        if events is None:
            self.held.append(route)
        else:
            self._fulfill(route, events)

    def _fulfill(self, route: Any, events: list[dict[str, Any]]) -> None:
        route.fulfill(
            status=200, headers=CORS if self.cors else {},
            content_type="text/event-stream", body=sse(*events),
        )

    def _next_held(self) -> Any:
        """The oldest held request, waiting (letting the page run) for one."""
        for _ in range(250):
            if self.held:
                return self.held.pop(0)
            self.page.wait_for_timeout(20)
        raise AssertionError("no chat stream request is waiting for a reply")

    def answer(self, *events: dict[str, Any]) -> None:
        self._fulfill(self._next_held(), list(events))

    def fail(self, status: int = 500) -> None:
        self._next_held().fulfill(
            status=status, headers=CORS if self.cors else {},
            content_type="application/json", body=json.dumps({"detail": "x"}),
        )

    def abort(self) -> None:
        self._next_held().abort()


def final(answer: str, citations: list[str] | None = None, **extra: Any) -> dict[str, Any]:
    """A `final` event with `answer`."""
    return {"type": "final", "answer": answer, "citations": citations or [],
            "refusal": False, "escalated": False, "request_id": "r", **extra}


class FakeApi:
    """Stubs POST /auth/session and POST /chat/stream (answering every question
    with `answer` as its one event); records what was sent."""

    def __init__(self, page: Any, answer: dict[str, Any]) -> None:
        self.answer = answer
        self.token_requests: list[dict[str, Any]] = []
        page.route("**/auth/session", self._token)
        self.chat = ChatRoutes(page, lambda body: [self.answer])

    @property
    def sent(self) -> list[dict[str, Any]]:
        return self.chat.sent

    def _token(self, route: Any) -> None:
        self.token_requests.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"token": "test-token", "expires_at": TOKEN_EXPIRES_AT}),
        )


ANSWER = {
    "answer": "Annual plans can be refunded within **30 days**.",
    "citations": ["refund_policy.md — Annual subscriptions", "sla.md — Uptime"],
    "refusal": False,
    "escalated": False,
}


def open_and_ask(page: Any, question: str) -> None:
    """Open the panel (if closed), wait for the connection and ask `question`."""
    if shadow_eval(page, "s.querySelector('[role=dialog]').hidden"):
        page.locator("#rag-widget-root .launcher").click()
    page.wait_for_function(
        "() => document.getElementById('rag-widget-root').shadowRoot"
        ".querySelector('.status').textContent === 'Connected'"
    )
    page.locator("#rag-widget-root .text-input").fill(question)
    page.locator("#rag-widget-root .text-input").press("Enter")
    page.wait_for_function(
        "() => document.getElementById('rag-widget-root').shadowRoot"
        ".querySelectorAll('.message.assistant:not(:has(.thinking))').length >= 2"
    )
