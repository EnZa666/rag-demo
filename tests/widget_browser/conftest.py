"""Fixtures for the widget browser tests (PER-14).

A local static server serves the real widget files the way the FastAPI app does
(`/` sample page, `/static`, `/widget`), so no backend, database or LLM is
needed. It also answers WebSocket handshakes on `/ws/*` (see `ws_server`), for
tests that need real handshakes: it records the offered subprotocols and
completes or refuses each handshake as the test plans.

Tests stub only the API: `POST /auth/session` with `page.route` and the
WebSocket with `page.route_web_socket`. The widget's own modules, DOMPurify and
`sessionStorage` are never stubbed.
"""
from __future__ import annotations

import base64
import hashlib
import os
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

STATIC = Path(__file__).resolve().parents[2] / "static"

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


@dataclass
class WsServer:
    """Test control for handshakes on `/ws/*`.

    `accept(n)` decides whether the n-th handshake (1-based) succeeds; a refused
    one gets 404, which the browser reports as error + close 1006 without ever
    opening. Each handshake's offered subprotocols are recorded in order.
    """

    accept: Callable[[int], bool] = lambda n: True
    handshakes: list[dict[str, object]] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def reset(self) -> None:
        with self.lock:
            self.accept = lambda n: True
            self.handshakes.clear()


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

    def end_headers(self) -> None:
        # `/?csp=<policy>` serves the sample page with that Content-Security-Policy
        # header, sent by the server so the browser really enforces it (a page
        # made by page.route counts as public and may not open local sockets).
        query = parse_qs(urlsplit(self.path).query)
        if urlsplit(self.path).path == "/" and "csp" in query:
            self.send_header("Content-Security-Policy", query["csp"][0])
        super().end_headers()

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/ws/") and "websocket" in self.headers.get("Upgrade", "").lower():
            self._websocket()
        else:
            super().do_GET()

    def _websocket(self) -> None:
        ws: WsServer = self.server.ws  # type: ignore[attr-defined]
        protocols = [p.strip() for p in self.headers.get("Sec-WebSocket-Protocol", "").split(",")]
        with ws.lock:
            ws.handshakes.append({"path": self.path, "protocols": [p for p in protocols if p]})
            accepted = ws.accept(len(ws.handshakes))
        if not accepted:
            self.send_error(404)
            return
        key = self.headers.get("Sec-WebSocket-Key", "")
        digest = hashlib.sha1((key + _WS_GUID).encode()).digest()
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", base64.b64encode(digest).decode())
        self.send_header("Sec-WebSocket-Protocol", "bearer")
        self.end_headers()
        self.wfile.flush()
        # Hold the connection open until the client goes away. Frames from the
        # page are intercepted by the test's route_web_socket and never get here.
        self.close_connection = True
        try:
            while self.connection.recv(4096):
                pass
        except OSError:
            pass

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass


@pytest.fixture(scope="session")
def _static_server() -> Iterator[ThreadingHTTPServer]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Handler, directory=str(STATIC)))
    httpd.ws = WsServer()  # type: ignore[attr-defined]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.fixture(scope="session")
def server_url(_static_server: ThreadingHTTPServer) -> str:
    return f"http://127.0.0.1:{_static_server.server_address[1]}"


@pytest.fixture
def ws_server(_static_server: ThreadingHTTPServer) -> Iterator[WsServer]:
    ws: WsServer = _static_server.ws  # type: ignore[attr-defined]
    ws.reset()
    yield ws
    ws.reset()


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
