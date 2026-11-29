"""The chat socket is open only while someone is looking at the chat (PER-21).

On Cloud Run an open WebSocket is an open, billed request, so the widget closes
its socket when the panel is minimised or the tab is hidden, and reconnects when
the panel opens again or the tab comes back. An answer still on its way keeps
the socket open until it arrives. A close made on purpose is not a failure: no
retry, no backoff, no "retrying" status, no question handed back.

Uses the fake-clock World from test_widget_reconnect.py (real handshakes, only
POST /auth/session stubbed). A hidden tab is emulated by overriding
document.visibilityState in the page; the widget's own code is untouched.
"""
from __future__ import annotations

from typing import Any

from test_widget_reconnect import MINUTE, World

RETRYING = "Can’t reach support — retrying…"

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


def set_visibility(w: World, value: str) -> None:
    w.page.evaluate(
        "(v) => { window.__rwVisibility = v;"
        " document.dispatchEvent(new Event('visibilitychange')); }",
        value,
    )
    w.settle()


def shadow(w: World, expr: str) -> Any:
    return w.page.evaluate(
        "() => { const s = document.getElementById('rag-widget-root').shadowRoot;"
        f" return ({expr}); }}"
    )


def minimise(w: World) -> None:
    w.page.locator("#rag-widget-root .minimise-btn").click()
    w.settle()


def open_panel(w: World) -> None:
    w.page.locator("#rag-widget-root .launcher").click()
    w.settle()


def status(w: World) -> str:
    return shadow(w, "s.querySelector('.status').textContent")


def open_sockets(w: World) -> int:
    return sum(1 for s in w.sockets if not s.closed)


# ── Minimise ────────────────────────────────────────────────────────────────


def test_minimise_closes_the_socket_and_nothing_reconnects(page, server_url, ws_server):
    w = World(page, server_url, ws_server)
    w.start()
    assert len(w.sockets) == 1 and open_sockets(w) == 1

    minimise(w)
    assert open_sockets(w) == 0, "minimising closes the socket"

    w.advance(10 * MINUTE, step=MINUTE)
    assert len(w.fetches) == 1 and len(w.sockets) == 1, "no token request or socket while closed"
    assert status(w) != RETRYING


def test_reopening_reconnects_and_the_next_question_goes_out(page, server_url, ws_server):
    w = World(page, server_url, ws_server)
    w.start()
    w.submit("q1")
    w.last().reply("a1")
    w.settle()
    minimise(w)
    w.advance(2 * MINUTE, step=MINUTE)

    open_panel(w)
    assert len(w.fetches) == 2 and len(w.sockets) == 2 and open_sockets(w) == 1
    assert w.fetches[1]["body"] == w.fetches[0]["body"], "same session"
    assert status(w) == "Connected"

    w.submit("q2")
    assert w.last().sent == [
        {"query": "q2", "corpus_id": "customer_support",
         "transcript": "User: q1\nAssistant: a1\nUser: q2\n", "stream": True},
    ]


def test_a_close_on_purpose_is_not_a_failure(page, server_url, ws_server):
    """The quiet close does not hand the question back, show "retrying", or add
    to the backoff: a failed handshake right after reopening retries after the
    base 3 s, as for a first failure."""
    # The second handshake (after reopening) fails; the third succeeds.
    w = World(page, server_url, ws_server, accept=lambda n: n != 2)
    w.start()
    minimise(w)
    assert shadow(w, "s.querySelector('.text-input').value") == ""
    assert status(w) != RETRYING

    open_panel(w)  # second handshake fails: a real failure, the first one
    assert len(w.fetches) == 2 and status(w) == RETRYING
    w.advance(2000)
    assert len(w.fetches) == 2
    w.advance(1000)
    assert len(w.fetches) == 3, "base 3 s retry: the quiet close did not count"
    assert status(w) == "Connected"


def test_reopening_does_not_skip_a_running_backoff(page, server_url, ws_server):
    w = World(page, server_url, ws_server, accept=lambda n: n != 1)  # first handshake fails
    w.start()
    assert status(w) == RETRYING and len(w.fetches) == 1

    minimise(w)
    open_panel(w)
    assert len(w.fetches) == 1, "reopening waits for the retry already scheduled"
    w.advance(3000)
    assert len(w.fetches) == 2 and status(w) == "Connected"


def test_a_retry_due_while_closed_does_nothing(page, server_url, ws_server):
    w = World(page, server_url, ws_server, accept=lambda n: n != 1)
    w.start()
    minimise(w)
    w.advance(10 * MINUTE, step=3000)
    assert len(w.fetches) == 1, "a retry that comes due while nobody is looking stops"

    open_panel(w)
    assert len(w.fetches) == 2 and status(w) == "Connected"


# ── Pending answer ──────────────────────────────────────────────────────────


def test_a_pending_answer_keeps_the_socket_until_it_arrives(page, server_url, ws_server):
    w = World(page, server_url, ws_server)
    w.start()
    w.submit("q1")
    minimise(w)
    assert open_sockets(w) == 1, "still waiting for the answer"
    w.advance(MINUTE)
    assert open_sockets(w) == 1

    w.last().reply("a1")
    w.settle()
    assert shadow(w, "!s.querySelector('.unread-dot').hidden") is True
    assert open_sockets(w) == 0, "closed once the answer arrived"
    w.advance(5 * MINUTE, step=MINUTE)
    assert len(w.fetches) == 1 and len(w.sockets) == 1

    open_panel(w)
    assert shadow(w, "s.querySelector('.unread-dot').hidden") is True
    assert len(w.sockets) == 2 and status(w) == "Connected"


# ── Hidden tab ──────────────────────────────────────────────────────────────


def test_hidden_tab_closes_and_visible_tab_reconnects(page, server_url, ws_server):
    page.add_init_script(VISIBILITY_SHIM)
    w = World(page, server_url, ws_server)
    w.start()
    assert open_sockets(w) == 1

    set_visibility(w, "hidden")
    assert open_sockets(w) == 0
    w.advance(10 * MINUTE, step=MINUTE)
    assert len(w.fetches) == 1 and len(w.sockets) == 1

    set_visibility(w, "visible")
    assert len(w.fetches) == 2 and len(w.sockets) == 2 and open_sockets(w) == 1
    assert status(w) == "Connected"


def test_showing_the_tab_with_the_panel_closed_connects_nothing(page, server_url, ws_server):
    page.add_init_script(VISIBILITY_SHIM)
    w = World(page, server_url, ws_server)
    w.start()
    minimise(w)
    set_visibility(w, "hidden")
    set_visibility(w, "visible")
    w.advance(MINUTE)
    assert len(w.fetches) == 1 and len(w.sockets) == 1 and open_sockets(w) == 0


def test_hidden_tab_keeps_a_pending_answer(page, server_url, ws_server):
    page.add_init_script(VISIBILITY_SHIM)
    w = World(page, server_url, ws_server)
    w.start()
    w.submit("q1")
    set_visibility(w, "hidden")
    assert open_sockets(w) == 1
    w.last().reply("a1")
    w.settle()
    assert open_sockets(w) == 0
    set_visibility(w, "visible")
    assert open_sockets(w) == 1 and status(w) == "Connected"


def test_page_load_in_a_hidden_tab_with_the_panel_saved_open_waits(page, server_url, ws_server):
    """A tab restored in the background (saved state: open) connects only once shown."""
    page.add_init_script(VISIBILITY_SHIM)
    page.add_init_script("window.__rwVisibility = 'hidden';"
                         "sessionStorage.setItem('rag_widget.state', 'compact');")
    w = World(page, server_url, ws_server)
    w.page.clock.install()
    w.page.goto(server_url + "/")
    w.page.wait_for_function(
        "() => document.getElementById('rag-widget-root')?.shadowRoot?.querySelector('.launcher')"
    )
    w.settle()
    assert w.fetches == [] and w.sockets == []

    set_visibility(w, "visible")
    assert len(w.fetches) == 1 and len(w.sockets) == 1
