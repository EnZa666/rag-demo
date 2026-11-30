"""The widget under a strict Content Security Policy (docs/embedding.md "Content Security Policy").

The test server sends the policy as a real response header (`/?csp=...`, see
conftest), and `POST /chat/stream` is not routed: the browser's own fetch
reaches the test server's scripted stream, so `connect-src` is really enforced
on it. Only `POST /auth/session` is stubbed. No `wss:` source is needed (PER-61).
"""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

import pytest
from widget_helpers import END, TOKEN_EXPIRES_AT, shadow_eval, sse, wait_for_widget

ANSWER = {"type": "final", "answer": "Refunds take **5 days**.",
          "citations": ["refunds.md — Timing"],
          "refusal": False, "escalated": False, "request_id": "r"}


def open_under_policy(page: Any, server_url: str, policy: str) -> list[str]:
    """Load the sample page with `policy`, open the widget; return CSP violations."""
    violations: list[str] = []
    page.on("console", lambda m: violations.append(m.text)
            if "Content Security Policy" in m.text else None)
    page.route("**/auth/session", lambda r: r.fulfill(
        status=200, content_type="application/json",
        body=json.dumps({"token": "t", "expires_at": TOKEN_EXPIRES_AT})))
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
        "'self' https://api.client.com",  # the subdomain example in docs/embedding.md: no wss:
        "'self'",                         # the reverse-proxy case in docs/embedding.md
    ],
)
def test_csp_readme_policies_let_the_widget_load_and_answer(
    page, server_url, chat_stream, connect_src
):
    chat_stream.script = [sse({"type": "status", "stage": "retrieving"}), 0.05, sse(ANSWER), END]
    policy = (
        "default-src 'none'; script-src 'self'; style-src 'self'; "
        f"connect-src {connect_src}"
    )
    violations = open_under_policy(page, server_url, policy)
    wait_for_widget(page)  # also waits for the widget stylesheet to apply
    wait_connected(page)

    page.locator("#rag-widget-root .text-input").fill("How long do refunds take?")
    page.locator("#rag-widget-root .text-input").press("Enter")
    page.wait_for_function(
        "() => [...document.getElementById('rag-widget-root').shadowRoot"
        ".querySelectorAll('.message.assistant .bubble')].pop().textContent.trim()"
        " === 'Refunds take 5 days.'"
    )
    assert violations == []
    assert len(chat_stream.requests) == 1, "a real request reached the server"
    assert chat_stream.requests[0].headers["authorization"] == "Bearer t"
    assert shadow_eval(page, "s.querySelectorAll('.message.assistant .bubble strong').length") == 1


def test_csp_connect_src_is_enforced_control(page, server_url, chat_stream):
    """Control: with this origin missing from `connect-src`, the widget's API
    requests are blocked (the token request first, so no chat request is ever
    made): the policy header really applies to the widget's fetches."""
    policy = (
        "default-src 'none'; script-src 'self'; style-src 'self'; "
        "connect-src https://api.client.com"
    )
    violations = open_under_policy(page, server_url, policy)
    page.wait_for_timeout(500)
    assert any("connect-src" in v for v in violations)
    assert chat_stream.requests == []


def test_csp_is_enforced_control(page, server_url):
    """Control: without the widget's origin in style-src its stylesheet is blocked,
    so the header above is really applied (and style-src is needed)."""
    policy = "default-src 'none'; script-src 'self'; style-src 'none'; connect-src 'self'"
    violations = open_under_policy(page, server_url, policy)
    page.wait_for_timeout(500)
    assert any("rag-widget.css" in v for v in violations)
    assert shadow_eval(
        page, "getComputedStyle(s.querySelector('.launcher')).borderRadius"
    ) != "50%"
