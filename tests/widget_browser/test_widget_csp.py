"""The widget under a strict Content Security Policy (docs/embedding.md "Content Security Policy").

The test server sends the policy as a real response header (`/?csp=...`, see
conftest), and the chat socket is not routed: the browser's own WebSocket opens
a real handshake against the test server, so `connect-src` is really enforced.
Only `POST /auth/session` is stubbed.
"""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

import pytest
from widget_helpers import shadow_eval, wait_for_widget


def open_under_policy(page: Any, server_url: str, policy: str) -> list[str]:
    """Load the sample page with `policy`, open the widget; return CSP violations."""
    violations: list[str] = []
    page.on("console", lambda m: violations.append(m.text)
            if "Content Security Policy" in m.text else None)
    page.route("**/auth/session", lambda r: r.fulfill(
        status=200, content_type="application/json",
        body=json.dumps({"token": "t", "expires_at": 0})))
    page.goto(server_url + "/?csp=" + quote(policy))
    wait_for_widget_or_unstyled(page)
    page.locator("#rag-widget-root .launcher").click()
    return violations


def wait_for_widget_or_unstyled(page: Any) -> None:
    page.wait_for_function(
        "() => document.getElementById('rag-widget-root')?.shadowRoot?.querySelector('.launcher')"
    )


def wait_connected(page: Any) -> None:
    page.wait_for_function(
        "() => document.getElementById('rag-widget-root').shadowRoot"
        ".querySelector('.status').textContent === 'Connected'"
    )


@pytest.mark.parametrize(
    "connect_src",
    [
        "'self' {http} {ws}",  # the subdomain example in docs/embedding.md, with this server as the API
        "'self'",              # the reverse-proxy case in docs/embedding.md: 'self' covers the wss: socket
    ],
)
def test_csp_readme_policies_let_the_widget_load_and_connect(
    page, server_url, ws_server, connect_src
):
    ws_origin = server_url.replace("http", "ws", 1)
    policy = (
        "default-src 'none'; script-src 'self' {http}; style-src 'self' {http}; "
        f"connect-src {connect_src}"
    ).format(http=server_url, ws=ws_origin)
    violations = open_under_policy(page, server_url, policy)
    wait_for_widget(page)  # also waits for the widget stylesheet to apply
    wait_connected(page)

    assert violations == []
    assert len(ws_server.handshakes) == 1, "a real socket reached the server"
    assert ws_server.handshakes[0]["protocols"] == ["bearer", "t"]


def test_csp_is_enforced_control(page, server_url, ws_server):
    """Control: without the widget's origin in style-src its stylesheet is blocked,
    so the header above is really applied (and style-src is needed)."""
    policy = "default-src 'none'; script-src 'self'; style-src 'none'; connect-src 'self'"
    violations = open_under_policy(page, server_url, policy)
    page.wait_for_timeout(500)
    assert any("rag-widget.css" in v for v in violations)
    assert shadow_eval(
        page, "getComputedStyle(s.querySelector('.launcher')).borderRadius"
    ) != "50%"
