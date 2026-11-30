"""Browser tests for the embeddable widget's first slice (PER-14).

Covers spec acceptance AC-1 (launcher position, style isolation both ways),
AC-3 (open, focus, answer with citations), AC-4 (closed widget makes no API
calls) and AC-16 (malicious answer runs no script). See
docs/floating-widget/spec.md.
"""
from __future__ import annotations

from typing import Any

import pytest
from widget_helpers import ANSWER, FakeApi, open_and_ask, shadow_eval, wait_for_widget

SNIPPET = '<script type="module" src="/widget/rag-widget.js" data-rag-widget></script>'

# Host page whose elements reuse the widget's class names, so a widget style
# leaking out of the shadow root would visibly change them.
HOST_BODY = """
<p id="host-p" class="message bubble">Host paragraph</p>
<button id="host-btn" class="launcher send-btn" type="button">Host button</button>
<input id="host-input" class="text-input">
"""

HOSTILE_CSS = "<style>* { color: red !important; font-size: 30px }</style>"

API_PATHS = ("/auth/session", "/chat")


def host_page(*, head: str = "", widget: bool = True) -> str:
    script = SNIPPET if widget else ""
    return (
        f"<!DOCTYPE html><html><head><meta charset='utf-8'>{head}</head>"
        f"<body>{HOST_BODY}{script}</body></html>"
    )


def serve_html(page: Any, url: str, html: str) -> None:
    """Fulfil one host page URL with `html`; every other request is real."""
    page.route(url, lambda route: route.fulfill(content_type="text/html", body=html))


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


DEMO_SLACK_JOIN_URL = (
    "https://join.slack.com/t/aiincubationlabs/shared_invite/zt-4hvqt35n4-Dr_eL6douLfOqgwKRwgwnA"
)


def test_sample_page_widget_footer_links_to_demo_slack_workspace(page, server_url):
    """PER-28: the demo page sets data-slack-join-url, so clients can join Slack."""
    page.goto(server_url + "/")
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()

    link = shadow_eval(
        page,
        "(() => { const a = s.querySelector('.footer-note a');"
        " return a && {href: a.href, text: a.textContent, target: a.target, rel: a.rel,"
        " note: a.parentElement.textContent, visible: a.offsetParent !== null}; })()",
    )
    assert link == {
        "href": DEMO_SLACK_JOIN_URL,
        "text": "Join demo Slack workspace",
        "target": "_blank",
        "rel": "noopener",
        "note": "Watch escalations arrive in real time → Join demo Slack workspace",
        "visible": True,
    }

WIDGET_STYLE_PROBE = """
[...s.querySelectorAll('.launcher, .title, .text-input, .corpus-btn, .bubble')].map(e => {
  const cs = getComputedStyle(e);
  return [e.className, cs.color, cs.fontSize, cs.width, cs.height];
})
"""


def widget_styles(page: Any, url: str) -> list[Any]:
    page.goto(url)
    wait_for_widget(page)
    # Open the panel so its elements have layout, then measure. The second
    # page in the same tab restores the open panel by itself (PER-19).
    if shadow_eval(page, "s.querySelector('[role=dialog]').hidden"):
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

    # One token for this session, then one streamed request for the same
    # session, with the token as a bearer header and never in the URL.
    assert len(api.token_requests) == 1
    session_id = api.token_requests[0]["session_id"]
    assert [r["url"] for r in api.chat.requests] == [f"{server_url}/chat/stream"]
    assert api.chat.requests[0]["authorization"] == "Bearer test-token"
    assert api.sent == [
        {
            "query": "What is the refund policy for annual subscriptions?",
            "corpus_id": "customer_support",
            "session_id": session_id,
            "transcript": "User: What is the refund policy for annual subscriptions?\n",
        }
    ]


MARKDOWN_ANSWER = {
    "answer": (
        "## Refund steps\n"
        "\n"
        "1. Open **Billing**\n"
        "2. Choose *Request refund*\n"
        "\n"
        "- Annual plans\n"
        "- Monthly plans\n"
        "\n"
        "See [the refund policy](https://example.com/refunds) for details.\n"
        "\n"
        "```\n"
        "curl -X POST /refunds <b>not bold</b>\n"
        "```\n"
        "\n"
        "Use `plan_id` from the invoice."
    ),
    "citations": ["refund_policy.md — Annual subscriptions"],
    "refusal": False,
    "escalated": False,
}

BUBBLE = "[...s.querySelectorAll('.message.assistant .bubble')].pop()"

# What the vendored marked must produce, after DOMPurify, for MARKDOWN_ANSWER.
MARKDOWN_PROBE = f"""(() => {{
  const b = {BUBBLE};
  const a = b.querySelector('a');
  return {{
    heading: [b.querySelector('h2')?.textContent, b.querySelectorAll('h1,h3,h4,h5,h6').length],
    ol: [...b.querySelectorAll('ol > li')].map(li => li.textContent),
    ul: [...b.querySelectorAll('ul > li')].map(li => li.textContent),
    strong: b.querySelector('ol strong')?.textContent,
    em: b.querySelector('ol em')?.textContent,
    link: a && [a.textContent, a.getAttribute('href')],
    code: b.querySelector('pre > code')?.textContent,
    codeHasTags: !!b.querySelector('pre b'),
    inlineCode: b.querySelector('p > code')?.textContent,
  }};
}})()"""


def test_markdown_answer_renders_heading_lists_link_and_code(page, server_url):
    FakeApi(page, MARKDOWN_ANSWER)
    page.goto(server_url + "/")
    wait_for_widget(page)

    open_and_ask(page, "How do I get a refund?")

    assert shadow_eval(page, MARKDOWN_PROBE) == {
        "heading": ["Refund steps", 0],
        "ol": ["Open Billing", "Choose Request refund"],
        "ul": ["Annual plans", "Monthly plans"],
        "strong": "Billing",
        "em": "Request refund",
        "link": ["the refund policy", "https://example.com/refunds"],
        "code": "curl -X POST /refunds <b>not bold</b>\n",
        "codeHasTags": False,
        "inlineCode": "plan_id",
    }
    assert page.locator("#rag-widget-root .citation-chip").all_inner_texts() == (
        MARKDOWN_ANSWER["citations"]
    )


def test_markdown_answer_with_embedded_html_runs_no_script(page, server_url):
    hostile = {
        "answer": (
            '## Title <img src=x onerror="window.__xss=1">\n'
            "\n"
            "- item <script>window.__xss=2</script>\n"
            '- [click](javascript:window.__xss=3)\n'
            "\n"
            '<div><img src=x onerror="window.__xss=4"></div>\n'
        ),
        "citations": [],
        "refusal": False,
        "escalated": False,
    }
    FakeApi(page, hostile)
    page.goto(server_url + "/")
    wait_for_widget(page)

    open_and_ask(page, "Tell me something")
    page.locator("#rag-widget-root .message.assistant .bubble a").last.click()
    page.wait_for_timeout(300)  # give any injected handler a chance to run

    assert page.evaluate("typeof window.__xss") == "undefined"
    assert shadow_eval(page, f"{BUBBLE}.querySelector('h2') !== null") is True
    assert shadow_eval(page, f"{BUBBLE}.querySelectorAll('ul > li').length") == 2
    assert shadow_eval(page, f"{BUBBLE}.querySelector('script')") is None
    assert shadow_eval(
        page, f"[...{BUBBLE}.querySelectorAll('img')].some(i => i.hasAttribute('onerror'))"
    ) is False
    assert shadow_eval(page, f"{BUBBLE}.querySelector('a').hasAttribute('href')") is False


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
