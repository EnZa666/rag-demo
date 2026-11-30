"""Token requests and streamed questions of the widget (PER-11 rules, PER-61).

Nothing stays open between answers: opening the panel asks `POST /auth/session`
for a token, and each question is one `POST /chat/stream` with that token as a
bearer header. The rules covered here:

* an open, idle panel makes one token request and nothing else (AC-8);
* a question is one streamed request; a broken one is never resent;
* failed token requests are retried with backoff (3 s, 6 s, 12 s … up to
  60 s), which stays under the POST /auth/session limit (10/min per IP);
* retries happen only while the panel is open and the tab visible, and
  reopening never skips a running backoff;
* closing the panel or hiding the tab never cancels a pending answer;
* a token that expires within 60 s is replaced before a question is sent
  (PER-62, AC-10);
* a `401` gets one new token and one resend; a second `401` in a row hands the
  question back with an error status (AC-10);
* a `429` hands the question back with "Too many messages…" (AC-13), and no
  other failure is resent.

Fake time comes from
`page.clock` (paused, advanced by `World.advance`). `POST /auth/session` and
whole `POST /chat/stream` responses are stubbed with `page.route`; the widget's
modules are real.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
from widget_helpers import ChatRoutes, final

MINUTE = 60_000
T0 = 1_800_000_000_000  # fake epoch (ms) the page clock starts from
RETRYING = "Can’t reach support — retrying…"
RATE_LIMITED = "Too many messages. Wait a minute and try again."
TOKEN_TTL_S = 1800  # auth.session_token_ttl_seconds

# After a step in which no request was seen, wait this long for a late one
# before moving the clock on. Every timer the widget sets starts a token request
# at once, so a quiet step means nothing is in flight.
IDLE_GRACE_MS = 40

# Lets a test switch document.visibilityState, as a browser does for a
# background tab, then fire the same visibilitychange event.
VISIBILITY_SHIM = """
Object.defineProperty(Document.prototype, 'visibilityState', {
  configurable: true, get() { return window.__rwVisibility || 'visible'; },
});
Object.defineProperty(Document.prototype, 'hidden', {
  configurable: true, get() { return (window.__rwVisibility || 'visible') === 'hidden'; },
});
"""


class World:
    """The widget on a page, with fake time, a stubbed token endpoint and held
    chat streams (answered by `reply()` or broken by `abort()`)."""

    def __init__(
        self,
        page: Any,
        server_url: str,
        *,
        token_status: Callable[[int], int] = lambda n: 200,
    ) -> None:
        self.page = page
        self.server_url = server_url
        self.token_status = token_status
        self.now = 0  # ms since the widget was opened, in page-clock time
        self.page_t0: int | None = None  # the page's Date.now() when `now` was 0
        self.fetches: list[dict[str, Any]] = []
        self.order: list[str] = []  # "token" / "chat", in the order requests were made
        self.websockets: list[str] = []
        self._events = 0  # bumps on every observed network event, for settle()

        page.route("**/auth/session", self._token)
        self.chat = ChatRoutes(page)  # every stream is held until the test acts
        page.on("request", self._request)
        page.on("websocket", lambda ws: self.websockets.append(ws.url))

    # ── Network stubs ────────────────────────────────────────────────────────

    def _token(self, route: Any) -> None:
        req = route.request
        self.fetches.append(
            {"t": self.now, "url": req.url, "method": req.method,
             "body": json.loads(req.post_data or "{}")}
        )
        n = len(self.fetches)
        status = self.token_status(n)
        # Valid for the token lifetime from the page's (fake) now, in unix seconds.
        assert self.page_t0 is not None, "token requested before the clock was paused"
        expires_at = (self.page_t0 + self.now) // 1000 + TOKEN_TTL_S
        body = {"token": f"tok-{n}", "expires_at": expires_at} if status == 200 else {"detail": "x"}
        route.fulfill(status=status, content_type="application/json", body=json.dumps(body))

    def _request(self, req: Any) -> None:
        self._events += 1
        if req.method == "POST" and req.url.endswith("/auth/session"):
            self.order.append("token")
        elif req.method == "POST" and req.url.endswith("/chat/stream"):
            self.order.append("chat")

    # ── Driving the page ─────────────────────────────────────────────────────

    def load(self) -> None:
        """Load the sample page with a paused clock."""
        self.page.clock.install(time=T0)
        self.page.goto(self.server_url + "/")
        self.page.wait_for_function(
            "() => document.getElementById('rag-widget-root')"
            "?.shadowRoot?.querySelector('.launcher')"
        )
        self.page.clock.pause_at(T0 + MINUTE)
        self.page_t0 = self.page.evaluate("() => Date.now()")
        self.settle()
        self._events = 0

    def start(self) -> None:
        """Load the page and open the widget at now=0."""
        self.load()
        self.open_panel()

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
        network after each step. Every delay the widget uses is a multiple of
        3 s, so steps of 3 s fire each timer exactly on time."""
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
                self.settle()
            if done >= ms:
                break

    def submit(self, query: str) -> None:
        """Type into the input and submit, even while the input is disabled
        (to prove the widget itself ignores the submit)."""
        self.page.evaluate(
            """(q) => {
              const s = document.getElementById('rag-widget-root').shadowRoot;
              s.querySelector('.text-input').value = q;
              s.querySelector('form').requestSubmit();
            }""",
            query,
        )
        self.settle()

    def reply(self, answer: str) -> None:
        self.chat.answer(final(answer))
        self.settle()

    def abort(self) -> None:
        self.chat.abort()
        self.settle()

    def fail(self, status: int) -> None:
        """Answer the held chat stream with a whole HTTP error reply."""
        self.chat.fail(status)
        self.settle()

    def minimise(self) -> None:
        self.page.locator("#rag-widget-root .minimise-btn").click()
        self.settle()

    def open_panel(self) -> None:
        self.page.locator("#rag-widget-root .launcher").click()
        self.settle()

    def set_visibility(self, value: str) -> None:
        self.page.evaluate(
            "(v) => { window.__rwVisibility = v;"
            " document.dispatchEvent(new Event('visibilitychange')); }",
            value,
        )
        self.settle()

    def shadow(self, expr: str) -> Any:
        return self.page.evaluate(
            "() => { const s = document.getElementById('rag-widget-root').shadowRoot;"
            f" return ({expr}); }}"
        )

    def status(self) -> str:
        return self.shadow("s.querySelector('.status').textContent")

    def status_is_error(self) -> bool:
        return self.shadow("s.querySelector('.status').classList.contains('error')")

    def saved(self) -> list[str]:
        """The contents of the messages saved in sessionStorage."""
        raw = self.page.evaluate("() => sessionStorage.getItem('rag_widget.messages')")
        return [m["content"] for m in json.loads(raw or "[]")]

    def input_state(self) -> dict[str, Any]:
        return self.shadow(
            "{value: s.querySelector('.text-input').value,"
            " disabled: s.querySelector('.text-input').disabled}"
        )


def max_per_minute(fetches: list[dict[str, Any]]) -> int:
    """Largest number of token requests in any 60-second window."""
    return max(
        (sum(1 for g in fetches if f["t"] <= g["t"] < f["t"] + MINUTE) for f in fetches),
        default=0,
    )


# ── Opening the panel ────────────────────────────────────────────────────────


def test_open_requests_one_token_and_shows_connected(page, server_url):
    w = World(page, server_url)
    w.start()

    assert len(w.fetches) == 1
    session_id = w.fetches[0]["body"]["session_id"]
    assert w.fetches[0] == {
        "t": 0, "url": f"{server_url}/auth/session", "method": "POST",
        "body": {"session_id": session_id},
    }
    assert w.status() == "Connected"
    assert w.chat.requests == [] and w.websockets == []


def test_idle_open_panel_makes_one_token_request_and_opens_nothing(page, server_url):
    """AC-8: ten idle minutes with the panel open: one POST /auth/session, no
    WebSocket, no other API request."""
    api_requests: list[str] = []
    page.on("request", lambda r: api_requests.append(f"{r.method} {r.url}")
            if "/widget/" not in r.url and "/static/" not in r.url and r.url != f"{server_url}/"
            else None)
    w = World(page, server_url)
    w.start()
    w.advance(10 * MINUTE, step=MINUTE)

    assert w.websockets == []
    assert api_requests == [f"POST {server_url}/auth/session"]
    assert w.status() == "Connected"


def test_minimise_and_reopen_keeps_the_token(page, server_url):
    w = World(page, server_url)
    w.start()
    w.minimise()
    w.advance(5 * MINUTE, step=MINUTE)
    w.open_panel()
    assert len(w.fetches) == 1, "the token is kept: no new request on reopening"
    assert w.status() == "Connected"
    w.submit("q1")
    assert w.chat.requests[0]["authorization"] == "Bearer tok-1"


# ── Questions ────────────────────────────────────────────────────────────────


def test_question_is_one_streamed_request_with_the_token(page, server_url):
    w = World(page, server_url)
    w.start()
    session_id = w.fetches[0]["body"]["session_id"]
    w.submit("q1")

    assert len(w.chat.requests) == 1
    request = w.chat.requests[0]
    assert request["url"] == f"{server_url}/chat/stream"
    assert request["authorization"] == "Bearer tok-1"
    assert "tok-" not in request["url"], "the token never goes in the URL"
    assert request["body"] == {
        "query": "q1", "corpus_id": "customer_support",
        "session_id": session_id, "transcript": "User: q1\n",
    }
    assert w.input_state()["disabled"] is True

    w.reply("a1")
    assert w.input_state()["disabled"] is False
    w.advance(10 * MINUTE, step=MINUTE)
    assert len(w.chat.requests) == 1 and len(w.fetches) == 1, "nothing more after the answer"

    w.submit("q2")
    assert w.chat.sent[1]["transcript"] == "User: q1\nAssistant: a1\nUser: q2\n"


def test_network_error_returns_the_question_and_is_not_resent(page, server_url):
    w = World(page, server_url)
    w.start()
    w.submit("q1")
    w.abort()  # the server may already have run the graph
    assert w.input_state() == {"value": "q1", "disabled": False}, (
        "unanswered question goes back to the input"
    )
    assert w.shadow("s.querySelector('.status').classList.contains('error')") is True

    w.advance(10 * MINUTE, step=3000)
    assert len(w.chat.requests) == 1, "not resent automatically"
    assert len(w.fetches) == 1, "a failed question does not start token retries"

    w.submit("q1")
    assert len(w.chat.requests) == 2
    assert w.chat.sent[1]["transcript"] == "User: q1\n", "no duplicate user line in the transcript"


def test_submit_while_pending_is_ignored(page, server_url):
    w = World(page, server_url)
    w.start()
    w.submit("q1")
    w.submit("q1 again")
    assert len(w.chat.requests) == 1


# ── Token retries ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("status", [503, 429])
def test_failing_token_requests_back_off_under_the_limit(page, server_url, status):
    w = World(page, server_url, token_status=lambda n: status)
    w.start()
    assert w.status() == RETRYING
    w.advance(400_000, step=3000)

    assert len(w.fetches) >= 8, f"kept retrying ({len(w.fetches)} requests)"
    assert max_per_minute(w.fetches) <= 5, f"max {max_per_minute(w.fetches)} token requests/min"
    gaps = [b["t"] - a["t"] for a, b in zip(w.fetches, w.fetches[1:])]
    assert gaps[:5] == [3000, 6000, 12000, 24000, 48000]
    assert max(gaps) <= 60_000, "backoff is capped at 60 s"
    assert gaps[5:] and all(g == 60_000 for g in gaps[5:]), "then every 60 s"
    assert w.status() == RETRYING and w.status_is_error()
    assert w.chat.requests == []


def test_a_retry_due_while_closed_does_nothing(page, server_url):
    w = World(page, server_url, token_status=lambda n: 503 if n == 1 else 200)
    w.start()
    assert w.status() == RETRYING
    w.minimise()
    w.advance(10 * MINUTE, step=3000)
    assert len(w.fetches) == 1, "a retry that comes due while nobody is looking stops"

    w.open_panel()
    assert len(w.fetches) == 2 and w.status() == "Connected"


def test_reopening_does_not_skip_a_running_backoff(page, server_url):
    w = World(page, server_url, token_status=lambda n: 503 if n == 1 else 200)
    w.start()
    assert w.status() == RETRYING and len(w.fetches) == 1

    w.minimise()
    w.open_panel()
    assert len(w.fetches) == 1, "reopening waits for the retry already scheduled"
    w.advance(3000)
    assert len(w.fetches) == 2 and w.status() == "Connected"


# ── Hidden tab ───────────────────────────────────────────────────────────────


def test_page_load_in_a_hidden_tab_with_the_panel_saved_open_waits(page, server_url):
    """A tab restored in the background (saved state: open) asks for a token
    only once shown."""
    page.add_init_script(VISIBILITY_SHIM)
    page.add_init_script("window.__rwVisibility = 'hidden';"
                         "sessionStorage.setItem('rag_widget.state', 'compact');")
    w = World(page, server_url)
    w.load()
    w.advance(MINUTE)
    assert w.fetches == []

    w.set_visibility("visible")
    assert len(w.fetches) == 1 and w.status() == "Connected"


def test_hidden_tab_stops_retries(page, server_url):
    page.add_init_script(VISIBILITY_SHIM)
    w = World(page, server_url, token_status=lambda n: 503 if n == 1 else 200)
    w.start()
    w.set_visibility("hidden")
    w.advance(10 * MINUTE, step=3000)
    assert len(w.fetches) == 1

    w.set_visibility("visible")
    assert len(w.fetches) == 2 and w.status() == "Connected"


def test_hidden_tab_keeps_a_pending_answer(page, server_url):
    page.add_init_script(VISIBILITY_SHIM)
    w = World(page, server_url)
    w.start()
    w.submit("q1")
    w.minimise()
    w.set_visibility("hidden")
    w.advance(MINUTE)
    w.reply("a1")
    assert w.shadow("!s.querySelector('.unread-dot').hidden") is True
    assert w.saved() == ["q1", "a1"]
    assert len(w.chat.requests) == 1 and len(w.fetches) == 1


# ── Expired tokens, 401 and 429 (PER-62) ─────────────────────────────────────


def test_token_valid_for_more_than_a_minute_is_reused(page, server_url):
    w = World(page, server_url)
    w.start()
    w.advance(28 * MINUTE, step=MINUTE)  # two minutes left
    w.submit("q1")
    assert len(w.fetches) == 1
    assert w.chat.requests[0]["authorization"] == "Bearer tok-1"


@pytest.mark.parametrize("idle_ms", [TOKEN_TTL_S * 1000 - 30_000, TOKEN_TTL_S * 1000 + 5 * MINUTE])
def test_send_with_an_expiring_token_gets_a_new_token_first(page, server_url, idle_ms):
    """AC-10: a token that expires within 60 s (or has expired) is replaced
    before the question is sent, and the visitor gets a normal answer."""
    w = World(page, server_url)
    w.start()
    w.advance(idle_ms, step=MINUTE // 2)
    assert len(w.fetches) == 1, "no refresh while idle"

    w.submit("q1")
    assert len(w.fetches) == 2
    assert w.order == ["token", "token", "chat"], "the new token comes before the question"
    assert len(w.chat.requests) == 1
    assert w.chat.requests[0]["authorization"] == "Bearer tok-2"

    w.reply("a1")
    assert w.saved() == ["q1", "a1"]
    assert w.status() == "Connected" and not w.status_is_error()
    assert w.input_state() == {"value": "", "disabled": False}


def test_one_401_gets_a_new_token_and_resends_once(page, server_url):
    """AC-10: the server ran no graph for a 401, so the question is resent once
    with a new token, and the answer is shown."""
    w = World(page, server_url)
    w.start()
    w.submit("q1")
    w.fail(401)

    assert len(w.fetches) == 2, "one new token"
    assert len(w.chat.requests) == 2, "one resend"
    assert [r["authorization"] for r in w.chat.requests] == ["Bearer tok-1", "Bearer tok-2"]
    assert w.chat.sent[1] == w.chat.sent[0], "the same question"
    assert w.order == ["token", "chat", "token", "chat"]
    assert w.input_state()["disabled"] is True, "still pending"

    w.reply("a1")
    assert w.saved() == ["q1", "a1"]
    assert w.status() == "Connected" and not w.status_is_error()
    assert w.input_state() == {"value": "", "disabled": False}

    w.submit("q2")
    assert w.chat.requests[2]["authorization"] == "Bearer tok-2", "the new token is kept"
    assert len(w.fetches) == 2


def test_two_401_in_a_row_return_the_question(page, server_url):
    """AC-10: a second 401 in a row hands the question back with an error."""
    w = World(page, server_url)
    w.start()
    w.submit("q1")
    w.fail(401)
    w.fail(401)

    assert len(w.fetches) == 2 and len(w.chat.requests) == 2
    assert w.input_state() == {"value": "q1", "disabled": False}
    assert w.status_is_error()
    assert "a1" not in w.saved()

    w.advance(10 * MINUTE, step=3000)
    assert len(w.fetches) == 2 and len(w.chat.requests) == 2, "nothing resent by itself"

    # Sending again by hand starts over with a new token (the rejected one is dropped).
    w.submit("q1")
    assert len(w.fetches) == 3
    assert w.chat.requests[2]["authorization"] == "Bearer tok-3"
    assert w.chat.sent[2]["transcript"] == "User: q1\n", "no duplicate user line"
    w.reply("a1")
    assert w.saved()[-1] == "a1"


def test_429_returns_the_question_with_a_rate_limit_message(page, server_url):
    """AC-13: the server ran no graph; the visitor is told to wait."""
    w = World(page, server_url)
    w.start()
    w.submit("q1")
    w.fail(429)

    assert w.input_state() == {"value": "q1", "disabled": False}
    assert w.status() == RATE_LIMITED and w.status_is_error()
    w.advance(10 * MINUTE, step=3000)
    assert len(w.chat.requests) == 1 and len(w.fetches) == 1, "not resent, no new token"

    w.submit("q1")
    assert w.chat.requests[1]["authorization"] == "Bearer tok-1"
    assert w.chat.sent[1]["transcript"] == "User: q1\n", "no duplicate user line"
    w.reply("a1")
    assert w.saved()[-1] == "a1"
    assert w.status() == "Connected"


@pytest.mark.parametrize("status", [403, 500, 503])
def test_other_http_errors_are_not_resent(page, server_url, status):
    w = World(page, server_url)
    w.start()
    w.submit("q1")
    w.fail(status)

    assert w.input_state() == {"value": "q1", "disabled": False}
    assert w.status() == "Connection error" and w.status_is_error()
    w.advance(5 * MINUTE, step=3000)
    assert len(w.chat.requests) == 1 and len(w.fetches) == 1


def test_failed_refresh_before_send_returns_the_question(page, server_url):
    """A token that cannot be renewed at send time: the question goes back and
    nothing is sent with the stale token."""
    w = World(page, server_url, token_status=lambda n: 200 if n == 1 else 503)
    w.start()
    w.advance(TOKEN_TTL_S * 1000, step=MINUTE)
    w.submit("q1")

    assert len(w.fetches) == 2 and w.chat.requests == []
    assert w.input_state() == {"value": "q1", "disabled": False}
    assert w.status() == "Connection error" and w.status_is_error()
