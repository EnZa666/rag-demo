"""Fixtures for the widget browser tests (PER-14).

A local static server serves the real widget files the way the FastAPI app does
(`/` sample page, `/static`, `/widget`), so no backend, database or LLM is
needed. Tests stub only the API: `POST /auth/session` with `page.route` and the
WebSocket with `page.route_web_socket`. The widget's own modules, DOMPurify and
`sessionStorage` are never stubbed.
"""
from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

STATIC = Path(__file__).resolve().parents[2] / "static"


class _Handler(SimpleHTTPRequestHandler):
    """Maps URLs like src/api/app.py: `/` → sample.html, `/static/*`, `/widget/*`."""

    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
        ".css": "text/css",
        ".html": "text/html",
    }

    def translate_path(self, path: str) -> str:
        path = path.split("?", 1)[0].split("#", 1)[0]
        if path == "/":
            return str(STATIC / "sample.html")
        for prefix, base in (("/widget/", STATIC / "widget"), ("/static/", STATIC)):
            if path.startswith(prefix):
                rel = path[len(prefix):]
                target = (base / rel).resolve()
                if base.resolve() in target.parents:
                    return str(target)
        return str(STATIC / "__not_found__")

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass


@pytest.fixture(scope="session")
def server_url() -> Iterator[str]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Handler, directory=str(STATIC)))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.fixture(scope="session")
def browser() -> Iterator[object]:
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except sync_api.Error as exc:
            # In CI a missing browser is a broken setup, not a reason to skip.
            if os.environ.get("CI"):
                raise
            pytest.skip(
                "Chromium is not installed; run "
                f"`uv run --extra dev playwright install chromium` ({exc.message.splitlines()[0]})"
            )
        yield browser
        browser.close()


@pytest.fixture
def page(browser: object) -> Iterator[object]:
    context = browser.new_context(viewport={"width": 1280, "height": 800})  # type: ignore[attr-defined]
    page = context.new_page()
    page.set_default_timeout(5000)
    try:
        yield page
    finally:
        context.close()
