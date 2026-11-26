"""Shared helpers for the widget browser tests (tests/widget_browser)."""
from __future__ import annotations

import json
from typing import Any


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


class FakeApi:
    """Stubs POST /auth/session and the chat WebSocket; records what was sent."""

    def __init__(self, page: Any, answer: dict[str, Any]) -> None:
        self.answer = answer
        self.token_requests: list[dict[str, Any]] = []
        self.ws_urls: list[str] = []
        self.sent: list[dict[str, Any]] = []
        page.route("**/auth/session", self._token)
        page.route_web_socket("**/ws/*", self._ws)

    def _token(self, route: Any) -> None:
        self.token_requests.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"token": "test-token", "expires_at": "2099-01-01T00:00:00Z"}),
        )

    def _ws(self, ws: Any) -> None:
        self.ws_urls.append(ws.url)

        def on_message(message: str | bytes) -> None:
            self.sent.append(json.loads(message))
            ws.send(json.dumps(self.answer))

        ws.on_message(on_message)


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
        ".querySelectorAll('.message.assistant').length >= 2"
    )
