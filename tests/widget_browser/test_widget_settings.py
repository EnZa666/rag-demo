"""Script-tag settings and reachability messages of the widget (PER-18).

Covers spec acceptance AC-2 (data-* settings are applied), AC-15 (bad values
fall back with one warning each; a second tag is ignored), AC-14 (API down:
"Can't reach support — retrying…", input disabled, connects on recovery) and
AC-10 (API on another origin that does not allow this site: "Chat is
unavailable on this site.", nothing sent).

The page is served from http://127.0.0.1:<port>; http://localhost:<port> is a
different origin, used as the "API on another origin".
"""
from __future__ import annotations

import json
from typing import Any

import pytest
from test_widget_reconnect import MINUTE, World
from widget_helpers import CORS, TOKEN_EXPIRES_AT, ChatRoutes, final, shadow_eval, wait_for_widget

RETRYING = "Can’t reach support — retrying…"
UNAVAILABLE = "Chat is unavailable on this site."
DEFAULT_COLOR = "rgb(26, 26, 46)"  # #1a1a2e
RED = "rgb(192, 57, 43)"  # #c0392b


def tag(**attrs: str) -> str:
    """A widget script tag with data-* attributes (values HTML-escaped)."""
    import html

    parts = "".join(f' data-{k.replace("_", "-")}="{html.escape(v)}"' for k, v in attrs.items())
    return f'<script type="module" src="/widget/rag-widget.js" data-rag-widget{parts}></script>'


def serve_page(page: Any, server_url: str, *tags: str) -> str:
    """Serve a host page with the given script tags at /host.html; return its URL."""
    url = server_url + "/host.html"
    html_doc = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'></head>"
        f"<body><h1>Host page</h1>{''.join(tags)}</body></html>"
    )
    page.route(url, lambda route: route.fulfill(content_type="text/html", body=html_doc))
    return url


def widget_warnings(page: Any) -> list[str]:
    """Start collecting the widget's console warnings; returns the live list."""
    found: list[str] = []
    page.on(
        "console",
        lambda m: found.append(m.text) if m.type == "warning" and "rag-widget" in m.text else None,
    )
    return found


def bg(page: Any, selector: str) -> str:
    return shadow_eval(page, f"getComputedStyle(s.querySelector('{selector}')).backgroundColor")


def box(page: Any, selector: str) -> dict[str, float]:
    b = page.locator(selector).bounding_box()
    assert b is not None
    return {"x": b["x"], "right": b["x"] + b["width"], "bottom": b["y"] + b["height"]}


def status(page: Any) -> str:
    return shadow_eval(page, "s.querySelector('.status').textContent")


def input_lock(page: Any) -> dict[str, Any]:
    return shadow_eval(
        page,
        "{readOnly: s.querySelector('.text-input').readOnly,"
        " ariaDisabled: s.querySelector('.text-input').getAttribute('aria-disabled'),"
        " send: s.querySelector('.send-btn').disabled}",
    )


LOCKED = {"readOnly": True, "ariaDisabled": "true", "send": True}
UNLOCKED = {"readOnly": False, "ariaDisabled": "false", "send": False}


def stub_api(page: Any, api_base: str, answer: str = "ok") -> dict[str, Any]:
    """Stub the token endpoint and chat stream under `api_base`, with CORS headers
    for any origin that asks (so a cross-origin API counts as "allowed")."""
    seen: dict[str, Any] = {"token_urls": []}

    def token(route: Any) -> None:
        if route.request.method == "OPTIONS":
            route.fulfill(status=204, headers=CORS)
            return
        seen["token_urls"].append(route.request.url)
        route.fulfill(status=200, headers=CORS, content_type="application/json",
                      body=json.dumps({"token": "t", "expires_at": TOKEN_EXPIRES_AT}))

    page.route(api_base + "/auth/session", token)
    seen["chat"] = ChatRoutes(page, lambda body: [final(answer)],
                              url=api_base + "/chat/stream", cors=True)
    return seen


def wait_status(page: Any, text: str) -> None:
    page.wait_for_function(
        "(t) => document.getElementById('rag-widget-root').shadowRoot"
        ".querySelector('.status').textContent === t",
        arg=text,
    )


# ── AC-2: settings are applied ──────────────────────────────────────────────


def test_settings_are_applied(page, server_url):
    warnings = widget_warnings(page)
    stub_api(page, server_url)
    url = serve_page(page, server_url, tag(
        position="bottom-left",
        offset="40",
        title="Meridian <b>Help</b>",
        primary_color="#c0392b",
        greeting="Hi from <i>Meridian</i>!",
        slack_join_url="https://join.slack.com/t/meridian-demo",
    ))
    page.goto(url)
    wait_for_widget(page)
    vh = page.viewport_size["height"]

    launcher = box(page, "#rag-widget-root .launcher")
    assert launcher["x"] == 40 and launcher["bottom"] == vh - 40
    assert bg(page, ".launcher") == RED

    page.locator("#rag-widget-root .launcher").click()
    panel = box(page, "#rag-widget-root [role=dialog]")
    assert panel["x"] == 40, "panel docked in the bottom-left corner"
    assert panel["bottom"] == vh - 40 - 72
    assert bg(page, ".header") == RED

    # Title and greeting are text, never HTML.
    assert shadow_eval(page, "s.querySelector('.title').textContent") == "Meridian <b>Help</b>"
    assert shadow_eval(page, "s.querySelector('.title b')") is None
    assert page.get_by_role("dialog", name="Meridian <b>Help</b>").is_visible()
    greeting = "s.querySelector('.message.assistant .bubble')"
    assert shadow_eval(page, f"{greeting}.textContent") == "Hi from <i>Meridian</i>!"
    assert shadow_eval(page, f"{greeting}.querySelector('i')") is None

    assert shadow_eval(page, "s.querySelector('.footer-note a').href") == (
        "https://join.slack.com/t/meridian-demo"
    )

    wait_status(page, "Connected")
    page.locator("#rag-widget-root .text-input").fill("hi")
    page.locator("#rag-widget-root .text-input").press("Enter")
    page.wait_for_function(
        "() => document.getElementById('rag-widget-root').shadowRoot"
        ".querySelectorAll('.message.assistant').length >= 2"
    )
    assert bg(page, ".message.user .bubble") == RED
    assert bg(page, ".send-btn") == RED
    assert warnings == []


def test_settings_accept_short_colour_and_zero_offset(page, server_url):
    warnings = widget_warnings(page)
    page.goto(serve_page(page, server_url, tag(primary_color="#c33", offset="0")))
    wait_for_widget(page)
    launcher = box(page, "#rag-widget-root .launcher")
    vw, vh = page.viewport_size["width"], page.viewport_size["height"]
    assert (launcher["right"], launcher["bottom"]) == (vw, vh)
    assert bg(page, ".launcher") == "rgb(204, 51, 51)"
    assert warnings == []


def test_settings_default_without_attributes(page, server_url):
    warnings = widget_warnings(page)
    page.goto(serve_page(page, server_url, tag()))
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    assert shadow_eval(page, "s.querySelector('.title').textContent") == "Support"
    assert shadow_eval(page, "s.querySelector('.footer-note')") is None, "no Slack link"
    assert warnings == []


# ── AC-15: bad values fall back with one warning each ───────────────────────


def test_settings_invalid_position_and_colour_fall_back_with_one_warning_each(
    page, server_url
):
    warnings = widget_warnings(page)
    page.goto(serve_page(page, server_url, tag(position="middle", primary_color="red;}")))
    wait_for_widget(page)

    launcher = box(page, "#rag-widget-root .launcher")
    vw, vh = page.viewport_size["width"], page.viewport_size["height"]
    assert (launcher["right"], launcher["bottom"]) == (vw - 20, vh - 20)
    assert bg(page, ".launcher") == DEFAULT_COLOR
    assert len(warnings) == 2
    assert sum("data-position" in w for w in warnings) == 1
    assert sum("data-primary-color" in w for w in warnings) == 1


@pytest.mark.parametrize(
    "attr,value",
    [
        ("offset", "201"),
        ("offset", "-5"),
        ("offset", "12.5"),
        ("offset", "20px"),
        ("primary-color", "#12345"),
        ("primary-color", "rgb(1,2,3)"),
        ("primary-color", "#c0392b; background: url(x)"),
        ("api-url", "/api"),
        ("api-url", "ftp://api.client.com"),
        ("api-url", "https://api.client.com/?key=1"),
        ("api-url", "javascript:alert(1)"),
        ("slack-join-url", "http://join.slack.com/t/x"),
        ("slack-join-url", "javascript:alert(1)"),
        ("title", "   "),
        ("greeting", ""),
    ],
)
def test_settings_each_invalid_value_warns_once(page, server_url, attr, value):
    warnings = widget_warnings(page)
    token_urls: list[str] = []
    page.route("**/auth/session", lambda r: (token_urls.append(r.request.url), r.abort()))
    page.goto(serve_page(page, server_url, tag(**{attr.replace("-", "_"): value})))
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    page.wait_for_timeout(200)

    assert len(warnings) == 1 and f"data-{attr}" in warnings[0], warnings
    # Defaults are used instead.
    assert box(page, "#rag-widget-root .launcher")["right"] == page.viewport_size["width"] - 20
    assert bg(page, ".launcher") == DEFAULT_COLOR
    assert token_urls == [server_url + "/auth/session"], "API URL falls back to the page origin"
    assert shadow_eval(page, "s.querySelector('.footer-note')") is None


@pytest.mark.parametrize("second_src", ["/widget/rag-widget.js", "/widget/rag-widget.js?v=2"])
def test_settings_second_tag_is_ignored_with_a_warning(page, server_url, second_src):
    warnings = widget_warnings(page)
    second = tag(title="Second").replace("/widget/rag-widget.js", second_src)
    page.goto(serve_page(page, server_url, tag(title="First"), second))
    wait_for_widget(page)
    page.wait_for_timeout(300)  # let a second module instance (other src) run

    assert page.evaluate("document.querySelectorAll('#rag-widget-root').length") == 1
    assert shadow_eval(page, "s.querySelector('.title').textContent") == "First"
    assert len(warnings) == 1 and "only one widget" in warnings[0], warnings


# ── data-api-url drives every API URL ───────────────────────────────────────


def test_settings_api_url_with_path_builds_every_api_url(page, server_url):
    port = server_url.rsplit(":", 1)[1]
    api = f"http://localhost:{port}/api"  # another origin, which allows this site
    seen = stub_api(page, api)
    page.goto(serve_page(page, server_url, tag(api_url=api + "/")))  # trailing / removed
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    wait_status(page, "Connected")
    page.locator("#rag-widget-root .text-input").fill("q1")
    page.locator("#rag-widget-root .text-input").press("Enter")
    page.wait_for_function(
        "() => [...document.getElementById('rag-widget-root').shadowRoot"
        ".querySelectorAll('.message.assistant .bubble')].pop().textContent.trim() === 'ok'"
    )

    assert seen["token_urls"] == [f"{api}/auth/session"]
    assert [r["url"] for r in seen["chat"].requests] == [f"{api}/chat/stream"]
    assert seen["chat"].requests[0]["authorization"] == "Bearer t"


# ── AC-14: API unreachable ──────────────────────────────────────────────────


def test_reachability_api_down_retries_then_connects(page, server_url):
    # Same origin, API failing (503) for the first two token requests.
    w = World(page, server_url, token_status=lambda n: 503 if n <= 2 else 200)
    w.start()
    assert status(page) == RETRYING
    assert input_lock(page) == LOCKED

    w.advance(3000)  # second attempt fails too: still retrying, backing off
    assert len(w.fetches) == 2 and status(page) == RETRYING
    assert input_lock(page) == LOCKED

    w.advance(6000)  # the stub has recovered
    assert len(w.fetches) == 3
    assert status(page) == "Connected"
    assert input_lock(page) == UNLOCKED
    w.submit("q1")
    assert len(w.chat.requests) == 1


def test_reachability_same_origin_network_error_keeps_retrying(page, server_url):
    """Only another origin can mean "not allowed"; on the same origin a network
    error is an outage."""
    attempts: list[str] = []
    page.route("**/auth/session", lambda r: (attempts.append(r.request.url), r.abort()))
    page.goto(server_url + "/")
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    wait_status(page, RETRYING)
    assert input_lock(page) == LOCKED
    assert len(attempts) == 1


def test_reachability_input_locked_until_a_token_arrives(page, server_url):
    """Focus still lands in the input on open, before the connection is up."""
    page.route("**/auth/session", lambda r: None)  # never answers
    page.goto(server_url + "/")
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    assert status(page) == "Connecting…"
    assert input_lock(page) == LOCKED
    assert shadow_eval(page, "s.activeElement && s.activeElement.className") == "text-input"
    page.keyboard.type("typed")
    assert shadow_eval(page, "s.querySelector('.text-input').value") == ""


# ── AC-10: API on another origin that does not allow this site ──────────────


def test_reachability_cross_origin_not_allowed_shows_unavailable(page, server_url):
    port = server_url.rsplit(":", 1)[1]
    # No stubs: the real local server sends no CORS headers, so the browser
    # blocks the token request exactly as for a site not in CORS_ALLOWED_ORIGINS.
    posts: list[str] = []
    sockets: list[str] = []
    page.on("request", lambda r: posts.append(r.url)
            if r.method == "POST" and "/auth/session" in r.url else None)
    page.on("websocket", lambda ws: sockets.append(ws.url))
    page.clock.install()

    page.goto(serve_page(page, server_url, tag(api_url=f"http://localhost:{port}")))
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    wait_status(page, UNAVAILABLE)
    assert input_lock(page) == LOCKED

    # No question can be sent, and nothing retries.
    page.locator("#rag-widget-root .text-input").press("Enter")
    page.evaluate(
        "() => { const s = document.getElementById('rag-widget-root').shadowRoot;"
        " s.querySelector('.text-input').value = 'q'; s.querySelector('form').requestSubmit(); }"
    )
    page.clock.run_for(10 * MINUTE)
    page.wait_for_timeout(300)
    assert status(page) == UNAVAILABLE
    assert len(posts) <= 1
    assert sockets == []
    assert shadow_eval(page, "s.querySelectorAll('.message.user').length") == 0


def test_reachability_cross_origin_failure_after_first_attempt_retries(page, server_url):
    """The "unavailable" verdict is for the first attempt only: a cross-origin API
    that answered once (here with a 503 that allows this site) and then drops
    out is an outage, so the widget keeps retrying."""
    port = server_url.rsplit(":", 1)[1]
    api = f"http://localhost:{port}"
    attempts: list[str] = []

    def token(route: Any) -> None:
        if route.request.method == "OPTIONS":
            route.fulfill(status=204, headers=CORS)
            return
        attempts.append(route.request.url)
        if len(attempts) == 1:
            route.fulfill(status=503, headers=CORS, content_type="application/json",
                          body=json.dumps({"detail": "x"}))
        else:
            route.abort()  # now a network error

    page.route(api + "/auth/session", token)
    page.clock.install()
    page.goto(serve_page(page, server_url, tag(api_url=api)))
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    wait_status(page, RETRYING)
    assert len(attempts) == 1

    page.clock.run_for(3000)
    for _ in range(50):
        if len(attempts) >= 2:
            break
        page.wait_for_timeout(20)
    assert len(attempts) == 2
    page.wait_for_timeout(200)
    assert status(page) == RETRYING
