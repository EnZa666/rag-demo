"""Browser tests for the embeddable widget's first slice (PER-14).

Covers spec acceptance AC-1 (launcher position, style isolation both ways),
AC-3 (open, focus, answer with citations), AC-4 (closed widget makes no API
calls) and AC-16 (malicious answer runs no script). See
docs/floating-widget/spec.md.
"""
from __future__ import annotations

import json
from typing import Any

import pytest

SNIPPET = '<script type="module" src="/widget/rag-widget.js" data-rag-widget></script>'

# Host page whose elements reuse the widget's class names, so a widget style
# leaking out of the shadow root would visibly change them.
HOST_BODY = """
<p id="host-p" class="message bubble">Host paragraph</p>
<button id="host-btn" class="launcher send-btn" type="button">Host button</button>
<input id="host-input" class="text-input">
"""

HOSTILE_CSS = "<style>* { color: red !important; font-size: 30px }</style>"

API_PATHS = ("/auth/session", "/chat", "/ws/")


def host_page(*, head: str = "", widget: bool = True) -> str:
    script = SNIPPET if widget else ""
    return (
        f"<!DOCTYPE html><html><head><meta charset='utf-8'>{head}</head>"
        f"<body>{HOST_BODY}{script}</body></html>"
    )


def serve_html(page: Any, url: str, html: str) -> None:
    """Fulfil one host page URL with `html`; every other request is real."""
    page.route(url, lambda route: route.fulfill(content_type="text/html", body=html))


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


# ── AC-1 ────────────────────────────────────────────────────────────────────


def test_sample_page_shows_round_launcher_20px_from_bottom_right(page, server_url):
    page.goto(server_url + "/")
    wait_for_widget(page)

    assert "Meridian Labs" in page.title()
    box = page.locator("#rag-widget-root .launcher").bounding_box()
    viewport = page.viewport_size
    assert box["width"] == 56 and box["height"] == 56
    assert viewport["width"] - (box["x"] + box["width"]) == pytest.approx(20, abs=0.5)
    assert viewport["height"] - (box["y"] + box["height"]) == pytest.approx(20, abs=0.5)

    host = page.evaluate(
        "() => { const h = document.getElementById('rag-widget-root');"
        " const cs = getComputedStyle(h);"
        " return {pos: cs.position, z: cs.zIndex, mode: h.shadowRoot && h.shadowRoot.mode}; }"
    )
    assert host == {"pos": "fixed", "z": "2147483000", "mode": "open"}
    assert shadow_eval(page, "s.querySelector('.launcher').getAttribute('aria-expanded')") == (
        "false"
    )


WIDGET_STYLE_PROBE = """
[...s.querySelectorAll('.launcher, .title, .text-input, .corpus-btn, .bubble')].map(e => {
  const cs = getComputedStyle(e);
  return [e.className, cs.color, cs.fontSize, cs.width, cs.height];
})
"""


def widget_styles(page: Any, url: str) -> list[Any]:
    page.goto(url)
    wait_for_widget(page)
    # Open the panel so its elements have layout, then measure.
    page.locator("#rag-widget-root .launcher").click()
    return shadow_eval(page, WIDGET_STYLE_PROBE)


def test_host_styles_do_not_change_the_widget(page, server_url):
    page.route("**/auth/session", lambda route: route.abort())
    serve_html(page, server_url + "/plain.html", host_page())
    serve_html(page, server_url + "/hostile.html", host_page(head=HOSTILE_CSS))

    plain = widget_styles(page, server_url + "/plain.html")
    hostile = widget_styles(page, server_url + "/hostile.html")

    assert plain == hostile
    assert all(color != "rgb(255, 0, 0)" for _, color, *_ in hostile)
    assert all(size != "30px" for _, _, size, *_ in hostile)
    # The hostile rule did apply to the host page itself.
    assert page.evaluate("getComputedStyle(document.getElementById('host-p')).color") == (
        "rgb(255, 0, 0)"
    )


HOST_STYLE_PROBE = """() => ['host-p', 'host-btn', 'host-input', 'body'].map(id => {
  const e = id === 'body' ? document.body : document.getElementById(id);
  const cs = getComputedStyle(e);
  return [id, cs.color, cs.backgroundColor, cs.fontSize, cs.fontFamily, cs.margin,
          cs.padding, cs.borderRadius, cs.width, cs.height, cs.boxSizing];
})"""


def test_widget_styles_do_not_change_the_host_page(page, server_url):
    serve_html(page, server_url + "/without.html", host_page(widget=False))
    serve_html(page, server_url + "/with.html", host_page())

    page.goto(server_url + "/without.html")
    without = page.evaluate(HOST_STYLE_PROBE)
    page.goto(server_url + "/with.html")
    wait_for_widget(page)
    with_widget = page.evaluate(HOST_STYLE_PROBE)

    assert with_widget == without


# ── AC-3 ────────────────────────────────────────────────────────────────────


def test_launcher_opens_compact_panel_and_question_gets_answer_with_citations(
    page, server_url
):
    api = FakeApi(page, ANSWER)
    page.goto(server_url + "/")
    wait_for_widget(page)

    page.locator("#rag-widget-root .launcher").click()

    assert shadow_eval(page, "s.querySelector('.launcher').getAttribute('aria-expanded')") == (
        "true"
    )
    assert shadow_eval(page, "!s.querySelector('[role=dialog]').hidden") is True
    assert shadow_eval(page, "s.activeElement && s.activeElement.className") == "text-input"
    panel = page.locator("#rag-widget-root [role=dialog]").bounding_box()
    assert panel["width"] == 380  # compact size on a desktop viewport

    open_and_ask(page, "What is the refund policy for annual subscriptions?")

    answer = page.locator("#rag-widget-root .message.assistant .bubble").last
    assert answer.inner_text() == "Annual plans can be refunded within 30 days."
    assert answer.locator("strong").inner_text() == "30 days"
    chips = page.locator("#rag-widget-root .message.assistant .citation-chip")
    assert chips.all_inner_texts() == ANSWER["citations"]

    # One token for this session, sent before the WebSocket for the same session.
    assert len(api.token_requests) == 1
    session_id = api.token_requests[0]["session_id"]
    assert api.ws_urls == [f"{server_url.replace('http', 'ws')}/ws/{session_id}"]
    assert "test-token" not in api.ws_urls[0]
    assert api.sent == [
        {
            "query": "What is the refund policy for annual subscriptions?",
            "corpus_id": "customer_support",
            "transcript": "User: What is the refund policy for annual subscriptions?\n",
        }
    ]


# ── AC-4 ────────────────────────────────────────────────────────────────────


def test_closed_widget_sends_no_api_requests(page, server_url):
    api_calls: list[str] = []
    page.on(
        "request",
        lambda req: api_calls.append(req.url) if any(p in req.url for p in API_PATHS) else None,
    )
    page.on("websocket", lambda ws: api_calls.append(ws.url))

    page.goto(server_url + "/")
    wait_for_widget(page)
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(1000)

    assert api_calls == []
    assert shadow_eval(page, "s.querySelector('[role=dialog]').hidden") is True


# ── AC-16 ───────────────────────────────────────────────────────────────────


def test_malicious_answer_runs_no_script(page, server_url):
    malicious = {
        "answer": (
            'Hi <img src=x onerror="window.__xss=1">'
            "<script>window.__xss=2</script>"
            '<a href="javascript:window.__xss=3">link</a>'
        ),
        "citations": ['<img src=x onerror="window.__xss=4">'],
        "refusal": False,
        "escalated": False,
    }
    FakeApi(page, malicious)
    page.goto(server_url + "/")
    wait_for_widget(page)

    open_and_ask(page, "Tell me something")
    page.locator("#rag-widget-root .message.assistant .bubble a").last.click()
    page.wait_for_timeout(300)  # give any injected handler a chance to run

    assert page.evaluate("typeof window.__xss") == "undefined"
    bubble = "[...s.querySelectorAll('.message.assistant .bubble')].pop()"
    assert shadow_eval(page, f"{bubble}.querySelector('script')") is None
    assert shadow_eval(page, f"{bubble}.querySelector('img').hasAttribute('onerror')") is False
    assert shadow_eval(page, f"{bubble}.querySelector('a').hasAttribute('href')") is False
    # Citations are plain text, never HTML.
    assert shadow_eval(page, "s.querySelector('.citation-chip img')") is None
    assert page.locator("#rag-widget-root .citation-chip").inner_text() == (
        malicious["citations"][0]
    )
