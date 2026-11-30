"""Fixtures for the widget browser tests (PER-14).

A local static server serves the real widget files the way the FastAPI app does
(`/` sample page, `/static`, `/widget`), so no backend, database or LLM is
needed. It also answers `POST …/chat/stream` (see `chat_stream`) with a
scripted Server-Sent Events response that the test writes chunk by chunk, with
real flushes: events split mid-line, several events in one chunk, a body that
ends without `final`, a connection cut mid-stream.

Tests stub only the API: `POST /auth/session` with `page.route`, and whole
`POST /chat/stream` responses with `page.route` (widget_helpers.ChatRoutes).
Streams read piece by piece come from the test server. The widget's own
modules, DOMPurify and `sessionStorage` are never stubbed.
"""
from __future__ import annotations

import json
import os
import queue
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from widget_helpers import CUT, END, sse

sync_api = pytest.importorskip("playwright.sync_api")

STATIC = Path(__file__).resolve().parents[2] / "static"

_STREAM_IDLE_S = 30  # a stream nobody writes to for this long is cut


@dataclass
class StreamRequest:
    """One POST /chat/stream the widget made, and the steps still to write."""

    path: str
    headers: dict[str, str]
    body: dict[str, Any]
    steps: queue.Queue = field(default_factory=queue.Queue)
    closed: threading.Event = field(default_factory=threading.Event)


@dataclass
class ChatStreamServer:
    """Test control for `POST …/chat/stream` on the test server.

    Each request is answered `200 text/event-stream` (chunked) at once; its body
    is what the test then writes to the newest request: `chunk()` raw text,
    `event()` one SSE event, `end()` a clean end, `cut()` a cut connection.
    `script`, if set, is written to every new request by itself (text or bytes, pauses
    in seconds, END, CUT).
    """

    requests: list[StreamRequest] = field(default_factory=list)
    script: list[Any] | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def reset(self) -> None:
        with self.lock:
            for req in self.requests:
                req.steps.put(CUT)
            self.requests.clear()
            self.script = None

    def _new(self, path: str, headers: dict[str, str], body: dict[str, Any]) -> StreamRequest:
        req = StreamRequest(path=path, headers=headers, body=body)
        with self.lock:
            for step in self.script or []:
                req.steps.put(step)
            self.requests.append(req)
        return req

    # ── Test side ─────────────────────────────────────────────────────────────

    def wait_for_requests(self, page: Any, n: int) -> None:
        """Wait (letting the page run) until `n` requests have arrived."""
        for _ in range(250):
            if len(self.requests) >= n:
                return
            page.wait_for_timeout(20)
        raise AssertionError(f"expected {n} chat stream requests, got {len(self.requests)}")

    def chunk(self, text: str | bytes) -> None:
        self.requests[-1].steps.put(text)

    def event(self, event: dict[str, Any]) -> None:
        self.chunk(sse(event))

    def end(self) -> None:
        self.requests[-1].steps.put(END)

    def cut(self) -> None:
        self.requests[-1].steps.put(CUT)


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
        # made by page.route counts as public and may not reach local servers).
        query = parse_qs(urlsplit(self.path).query)
        if urlsplit(self.path).path == "/" and "csp" in query:
            self.send_header("Content-Security-Policy", query["csp"][0])
        super().end_headers()

    def do_POST(self) -> None:  # noqa: N802
        if not urlsplit(self.path).path.endswith("/chat/stream"):
            self.send_error(404)
            return
        server: ChatStreamServer = self.server.chat_stream  # type: ignore[attr-defined]
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        req = server._new(
            self.path,
            {k.lower(): v for k, v in self.headers.items()},
            json.loads(raw or b"{}"),
        )
        # Chunked HTTP/1.1, as Cloud Run streams: a body closed without its
        # last chunk is a network error in the browser, not a clean end.
        self.protocol_version = "HTTP/1.1"
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.flush()
        try:
            while True:
                try:
                    step = req.steps.get(timeout=_STREAM_IDLE_S)
                except queue.Empty:
                    break
                if step == CUT:
                    break
                if step == END:
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                    break
                if isinstance(step, (int, float)):
                    time.sleep(step)
                    continue
                data = step if isinstance(step, bytes) else step.encode()
                self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
                self.wfile.flush()
        except OSError:
            pass  # the page went away
        finally:
            req.closed.set()

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass


@pytest.fixture(scope="session")
def _static_server() -> Iterator[ThreadingHTTPServer]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Handler, directory=str(STATIC)))
    httpd.daemon_threads = True
    httpd.chat_stream = ChatStreamServer()  # type: ignore[attr-defined]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.chat_stream.reset()  # type: ignore[attr-defined]
        httpd.shutdown()
        httpd.server_close()


@pytest.fixture(scope="session")
def server_url(_static_server: ThreadingHTTPServer) -> str:
    return f"http://127.0.0.1:{_static_server.server_address[1]}"


@pytest.fixture
def chat_stream(_static_server: ThreadingHTTPServer) -> Iterator[ChatStreamServer]:
    server: ChatStreamServer = _static_server.chat_stream  # type: ignore[attr-defined]
    server.reset()
    yield server
    server.reset()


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
