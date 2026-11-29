"""Reconnect behaviour of the widget (static/widget/rag-widget.js), PER-11 rules.

Ported from the Node harness (tests/widget_harness.js, PER-16) with the same
nine scenarios and assertions:

* a token is fetched before every connect and sent as a subprotocol, never in
  the URL;
* a message closed with 4401 is resent exactly once;
* other closes never resend (no double answers);
* reconnect loops back off enough to stay under the POST /auth/session limit
  (10/min per IP).

Fake time comes from `page.clock` (paused, advanced by `World.advance`).
Handshakes are real: the local server completes or refuses them (`ws_server`)
and records the subprotocols offered. `page.route_web_socket` sits between page
and server to record the frames the widget sends, reply, and close with a given
code. Only `POST /auth/session` is stubbed; the widget's modules are real.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

MINUTE = 60_000
T0 = 1_800_000_000_000  # fake epoch (ms) the page clock starts from

# Closes that are not 4401. A browser cannot be sent 1006 (it is reserved for
# "closed without a close frame"); 1001 ("going away", e.g. a deploy) takes the
# same branch in the widget: any code other than 4401.
CLOSE_OTHER = 1001
CLOSE_TOKEN_EXPIRED = 4401

# After a step in which no request was seen, wait this long for a late one
# before moving the clock on. Every timer the widget sets starts a token request
# at once, so a quiet step means nothing is in flight.
IDLE_GRACE_MS = 40


class Sock:
    """One WebSocket the widget opened, as seen through route_web_socket."""

    def __init__(self, route: Any, index: int) -> None:
        self.route = route
        self.index = index
        self.url: str = route.url
        self.sent: list[dict[str, Any]] = []
        self.closed = False

    def server_close(self, code: int) -> None:
        self.closed = True
        self.route.close(code=code)

    def reply(self, answer: str) -> None:
        self.route.send(json.dumps({"answer": answer, "citations": []}))


class World:
    """The widget on a page, with fake time, a stubbed token endpoint and
    recorded sockets. Mirrors makeWorld() in the old Node harness."""

    def __init__(
        self,
        page: Any,
        server_url: str,
        ws_server: Any,
        *,
        token_status: Callable[[int], int] = lambda n: 200,
        accept: Callable[[int], bool] = lambda n: True,
    ) -> None:
        self.page = page
        self.server_url = server_url
        self.ws_server = ws_server
        self.token_status = token_status
        self.now = 0  # ms since the widget was opened, in page-clock time
        self.fetches: list[dict[str, Any]] = []
        self.sockets: list[Sock] = []
        self._events = 0  # bumps on every observed network event, for settle()

        ws_server.accept = accept
        page.route("**/auth/session", self._token)
        page.route_web_socket(re.compile(r"/ws/"), self._socket)

    # ── Network stubs ────────────────────────────────────────────────────────

    def _token(self, route: Any) -> None:
        req = route.request
        self.fetches.append(
            {"t": self.now, "url": req.url, "method": req.method,
             "body": json.loads(req.post_data or "{}")}
        )
        self._events += 1
        n = len(self.fetches)
        status = self.token_status(n)
        body = {"token": f"tok-{n}", "expires_at": 0} if status == 200 else {"detail": "x"}
        route.fulfill(status=status, content_type="application/json", body=json.dumps(body))

    def _socket(self, route: Any) -> None:
        sock = Sock(route, len(self.sockets))
        self.sockets.append(sock)
        self._events += 1

        def on_message(message: str | bytes) -> None:
            sock.sent.append(json.loads(message))
            self._events += 1

        def on_close(code: int | None, reason: str | None) -> None:
            sock.closed = True
            self._events += 1

        route.on_message(on_message)
        route.on_close(on_close)
        route.connect_to_server()  # real handshake: ws_server accepts or refuses it

    # ── Driving the page ─────────────────────────────────────────────────────

    def start(self) -> None:
        """Load the sample page with a paused clock and open the widget at now=0."""
        self.page.clock.install(time=T0)
        self.page.goto(self.server_url + "/")
        self.page.wait_for_function(
            "() => document.getElementById('rag-widget-root')"
            "?.shadowRoot?.querySelector('.launcher')"
        )
        self.page.clock.pause_at(T0 + MINUTE)
        self.page.locator("#rag-widget-root .launcher").click()
        self.settle()

    def settle(self) -> None:
        """Let real network round trips finish: wait until no new event for a while."""
        stable = 0
        last = -1
        while stable < 3:
            self.page.wait_for_timeout(25)
            if self._events == last:
                stable += 1
            else:
                stable = 0
                last = self._events

    def advance(self, ms: int, step: int | None = None) -> None:
        """Run page timers for `ms` of fake time, `step` ms at a time, settling the
        network after each step (the harness ran timers in order the same way).
        Every delay the widget uses is a multiple of 3 s, so steps of 3 s fire
        each timer exactly on time."""
        step = step or ms
        done = 0
        while True:
            chunk = min(step, ms - done)
            # Timers fire at the end of the chunk, and their requests reach the
            # route handlers while run_for is still running, so `now` moves first.
            self.now += chunk
            done += chunk
            before = self._events
            self.page.clock.run_for(chunk)
            self.page.wait_for_timeout(IDLE_GRACE_MS)
            if self._events != before:
                self.settle()  # something fired: wait for its round trips to finish
            if done >= ms:
                break

    def submit(self, query: str) -> None:
        """Type into the input and submit, even while the input is disabled
        (as the harness did, to prove the widget itself ignores the submit)."""
        self.page.evaluate(
            """(q) => {
              const s = document.getElementById('rag-widget-root').shadowRoot;
              s.querySelector('.text-input').value = q;
              s.querySelector('form').requestSubmit();
            }""",
            query,
        )
        self.settle()

    def input_state(self) -> dict[str, Any]:
        return self.page.evaluate(
            """() => { const i = document.getElementById('rag-widget-root')
                         .shadowRoot.querySelector('.text-input');
                       return {value: i.value, disabled: i.disabled}; }"""
        )

    def last(self) -> Sock:
        return self.sockets[-1]

    def protocols(self, index: int) -> list[str]:
        return list(self.ws_server.handshakes[index]["protocols"])


def max_per_minute(fetches: list[dict[str, Any]]) -> int:
    """Largest number of token requests in any 60-second window."""
    return max(
        (sum(1 for g in fetches if f["t"] <= g["t"] < f["t"] + MINUTE) for f in fetches),
        default=0,
    )


# ── Scenarios ────────────────────────────────────────────────────────────────


def test_reconnect_token_requested_before_connect(page, server_url, ws_server):
    w = World(page, server_url, ws_server)
    w.start()

    assert len(w.fetches) == 1
    session_id = w.fetches[0]["body"]["session_id"]
    assert w.fetches[0] == {
        "t": 0, "url": f"{server_url}/auth/session", "method": "POST",
        "body": {"session_id": session_id},
    }
    assert len(w.sockets) == 1
    assert w.last().url == f"{server_url.replace('http', 'ws')}/ws/{session_id}"
    assert w.protocols(0) == ["bearer", "tok-1"]
    assert "tok-" not in w.last().url, "token must not appear in the URL"


def test_reconnect_resends_once_after_4401(page, server_url, ws_server):
    w = World(page, server_url, ws_server)
    w.start()
    first = w.last()
    w.submit("q1")
    assert len(first.sent) == 1
    payload = first.sent[0]
    assert payload == {"query": "q1", "corpus_id": "customer_support", "transcript": "User: q1\n", "stream": True}

    first.server_close(CLOSE_TOKEN_EXPIRED)
    w.advance(0)  # reconnects right away with a new token
    assert len(w.fetches) == 2
    second = w.last()
    assert second is not first
    assert w.protocols(1) == ["bearer", "tok-2"]
    assert second.sent == [payload], "pending message resent exactly once"

    second.reply("a1")
    w.advance(10 * MINUTE, step=MINUTE)
    assert len(w.sockets) == 2, "no further reconnects after the answer"
    assert len(second.sent) == 1, "answered message is not sent again"
    assert w.input_state()["disabled"] is False

    w.submit("q2")
    assert second.sent[1]["transcript"] == "User: q1\nAssistant: a1\nUser: q2\n"


def test_reconnect_other_close_does_not_resend(page, server_url, ws_server):
    w = World(page, server_url, ws_server)
    w.start()
    first = w.last()
    w.submit("q1")
    first.server_close(CLOSE_OTHER)  # the server may already have run the graph
    w.settle()
    assert w.input_state() == {"value": "q1", "disabled": False}, (
        "unanswered question goes back to the input"
    )

    w.advance(3000)  # existing 3-second retry, with a new token
    assert len(w.fetches) == 2
    second = w.last()
    assert second.sent == [], "not resent automatically"

    w.submit("q1")
    assert len(second.sent) == 1
    assert second.sent[0]["transcript"] == "User: q1\n", "no duplicate user line in the transcript"


def test_reconnect_handshake_failure_after_4401_keeps_message(page, server_url, ws_server):
    # The second handshake fails (e.g. a deploy in progress); the others succeed.
    w = World(page, server_url, ws_server, accept=lambda n: n != 2)
    w.start()
    w.submit("q1")
    payload = w.last().sent[0]
    w.last().server_close(CLOSE_TOKEN_EXPIRED)
    w.advance(0)
    assert len(w.sockets) == 2 and w.last().sent == []
    w.advance(3000)
    third = w.last()
    assert len(w.sockets) == 3
    assert third.sent == [payload]
    total = sum(len(s.sent) for s in w.sockets)
    assert total == 2, "sent once originally and once after reconnecting"


def test_reconnect_submit_while_pending_is_ignored(page, server_url, ws_server):
    w = World(page, server_url, ws_server)
    w.start()
    w.submit("q1")
    w.submit("q1 again")
    assert len(w.last().sent) == 1


def test_reconnect_failing_handshakes_stay_under_token_limit(page, server_url, ws_server):
    w = World(page, server_url, ws_server, accept=lambda n: False)
    w.start()
    w.advance(400_000, step=3000)

    assert len(w.fetches) >= 8, f"kept retrying ({len(w.fetches)} requests)"
    assert max_per_minute(w.fetches) <= 5, f"max {max_per_minute(w.fetches)} token requests/min"
    gaps = [b["t"] - a["t"] for a, b in zip(w.fetches, w.fetches[1:])]
    assert gaps[:5] == [3000, 6000, 12000, 24000, 48000]
    assert max(gaps) <= 60_000, "backoff is capped at 60 s"


def test_reconnect_rate_limited_token_requests_back_off(page, server_url, ws_server):
    w = World(page, server_url, ws_server, token_status=lambda n: 200 if n == 1 else 429)
    w.start()
    w.submit("q1")
    w.last().server_close(CLOSE_TOKEN_EXPIRED)
    w.advance(10 * MINUTE, step=3000)

    assert len(w.sockets) == 1, "no socket without a token"
    assert max_per_minute(w.fetches) <= 6, f"max {max_per_minute(w.fetches)} token requests/min"
    assert len(w.fetches) <= 15, f"{len(w.fetches)} token requests in 10 minutes"


def test_reconnect_repeated_4401_backs_off(page, server_url, ws_server):
    w = World(page, server_url, ws_server)
    w.start()
    w.submit("q1")
    # A server that closes every message with 4401 (e.g. a broken clock).
    for _ in range(200):  # 10 minutes in 3 s steps
        s = w.last()
        if not s.closed and s.sent:
            s.server_close(CLOSE_TOKEN_EXPIRED)
        w.advance(3000)

    assert len(w.fetches) >= 8, f"kept reconnecting ({len(w.fetches)} requests)"
    assert max_per_minute(w.fetches) <= 6, f"max {max_per_minute(w.fetches)} token requests/min"


def test_reconnect_stable_connection_resets_backoff(page, server_url, ws_server):
    # Four failed handshakes build up the backoff; the fifth connects.
    w = World(page, server_url, ws_server, accept=lambda n: n >= 5)
    w.start()
    w.advance(4 * MINUTE, step=3000)
    assert len(w.sockets) == 5 and not w.last().closed

    w.advance(2 * MINUTE, step=MINUTE)  # healthy for two minutes
    before = len(w.fetches)
    w.last().server_close(CLOSE_OTHER)
    w.settle()
    w.advance(3000)
    assert len(w.fetches) == before + 1, "reconnects after the base 3 s again"
