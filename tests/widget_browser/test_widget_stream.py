"""Streamed turns in the widget (PER-51, PER-54, PER-61; PER-47 AC-8).

Each question is one `POST /chat/stream`. The server answers with progress
events, then (for a sourced answer) one `sources` event and `token` events with
the answer text, then one `final` event, as Server-Sent Events. The thinking
bubble shows "Searching documents…" and then "Writing answer…"; on `sources`
the chips appear, and the bubble grows with each token, rendered as sanitized
Markdown. `final` (or an event with no `type`) is the answer: it replaces the
streamed bubble and is the only thing stored. A stream that breaks before
`final` hands the question back and is never resent.

The stream comes from the test server's scripted `/chat/stream` handler
(conftest `chat_stream`): each test writes the server's events (or raw chunks)
one by one, with real flushes, and checks the page in between. The widget's own
modules, React, marked, DOMPurify and sessionStorage are never stubbed.
"""
from __future__ import annotations

import json
from typing import Any

import pytest
from widget_helpers import TOKEN_EXPIRES_AT, shadow_eval, sse, wait_for_widget

QUESTION = "What is the refund policy?"
RETRIEVING = {"type": "status", "stage": "retrieving"}
GENERATING = {"type": "status", "stage": "generating"}
FINAL = {
    "type": "final",
    "answer": "Annual plans can be refunded within **30 days**.",
    "citations": ["refund_policy.md — Annual subscriptions"],
    "refusal": False,
    "escalated": False,
    "request_id": "r1",
}
ERROR_ANSWER = "Sorry, something went wrong. Please try again."

INPUT = "#rag-widget-root .text-input"


class ScriptedApi:
    """Stubbed token endpoint and the test server's scripted chat stream.
    Nothing is written back until the test calls `send()` (or `chunk()`), so
    the page can be checked after every event."""

    def __init__(self, page: Any, server: Any) -> None:
        self.server = server
        page.route("**/auth/session", lambda r: r.fulfill(
            status=200, content_type="application/json",
            body=json.dumps({"token": "t", "expires_at": TOKEN_EXPIRES_AT})))

    @property
    def sent(self) -> list[dict[str, Any]]:
        return [r.body for r in self.server.requests]

    def send(self, page: Any, message: dict[str, Any]) -> None:
        self.chunk(page, sse(message))

    def chunk(self, page: Any, text: str | bytes) -> None:
        self.server.chunk(text)
        page.wait_for_timeout(50)  # let the page handle it

    def end(self) -> None:
        self.server.end()

    def cut(self) -> None:
        self.server.cut()


def start(page: Any, server_url: str, server: Any) -> ScriptedApi:
    api = ScriptedApi(page, server)
    page.goto(server_url + "/")
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    page.wait_for_function(
        "() => document.getElementById('rag-widget-root').shadowRoot"
        ".querySelector('.status').textContent === 'Connected'"
    )
    return api


def ask(page: Any, api: ScriptedApi, question: str = QUESTION) -> None:
    before = len(api.sent)
    page.locator(INPUT).fill(question)
    page.locator(INPUT).press("Enter")
    for _ in range(50):
        if len(api.sent) > before:
            return
        page.wait_for_timeout(20)
    raise AssertionError("the question was never sent")


def thinking_text(page: Any) -> str | None:
    return shadow_eval(page, "s.querySelector('.bubble.thinking')?.textContent ?? null")


def assistant_bubbles(page: Any) -> list[str]:
    """Text of every assistant bubble after the greeting, thinking bubble excluded."""
    return shadow_eval(
        page,
        "[...s.querySelectorAll('.message.assistant .bubble:not(.thinking)')].slice(1)"
        ".map(b => b.textContent.trim())",
    )


def stored_messages(page: Any) -> list[dict[str, Any]]:
    return json.loads(page.evaluate("() => sessionStorage.getItem('rag_widget.messages')") or "[]")


def input_disabled(page: Any) -> bool:
    return page.locator(INPUT).is_disabled()


def test_streamed_turn_shows_progress_then_final(page, server_url, chat_stream):
    api = start(page, server_url, chat_stream)
    ask(page, api)
    session_id = page.evaluate("() => sessionStorage.getItem('rag_widget.session_id')")
    assert api.sent == [{
        "query": QUESTION, "corpus_id": "customer_support",
        "session_id": session_id, "transcript": f"User: {QUESTION}\n",
    }]
    request = api.server.requests[0]
    assert request.path == "/chat/stream"
    assert request.headers["authorization"] == "Bearer t"
    assert request.headers["content-type"] == "application/json"
    assert thinking_text(page) == "Thinking"

    api.send(page, RETRIEVING)
    assert thinking_text(page) == "Searching documents…"
    assert input_disabled(page), "a progress event does not end the turn"

    api.send(page, GENERATING)
    assert thinking_text(page) == "Writing answer…"
    assert assistant_bubbles(page) == []
    assert input_disabled(page)

    api.send(page, FINAL)
    assert thinking_text(page) is None
    assert assistant_bubbles(page) == ["Annual plans can be refunded within 30 days."]
    assert shadow_eval(page, "s.querySelectorAll('.message.assistant .bubble strong').length") == 1
    assert shadow_eval(page, "[...s.querySelectorAll('.citation-chip')].map(c => c.textContent)") == [
        "refund_policy.md — Annual subscriptions"
    ]
    assert not input_disabled(page)

    # Only the final answer is stored: no progress text.
    messages = stored_messages(page)
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[1]["content"] == FINAL["answer"]
    assert "Searching" not in json.dumps(messages) and "Writing answer" not in json.dumps(messages)
    transcript = page.evaluate("() => sessionStorage.getItem('rag_widget.transcript')")
    assert transcript == f"User: {QUESTION}\nAssistant: {FINAL['answer']}\n"


def test_next_turn_starts_with_thinking_again(page, server_url, chat_stream):
    api = start(page, server_url, chat_stream)
    ask(page, api)
    api.send(page, RETRIEVING)
    api.send(page, GENERATING)
    api.send(page, FINAL)
    ask(page, api, "And monthly plans?")
    assert thinking_text(page) == "Thinking"


def test_message_without_type_renders_as_the_answer(page, server_url, chat_stream):
    api = start(page, server_url, chat_stream)
    ask(page, api)
    api.send(page, RETRIEVING)
    untyped = {k: v for k, v in FINAL.items() if k not in ("type", "request_id")}
    api.send(page, untyped)
    assert thinking_text(page) is None
    assert assistant_bubbles(page) == ["Annual plans can be refunded within 30 days."]
    assert not input_disabled(page)
    assert stored_messages(page)[-1]["content"] == FINAL["answer"]


def test_relevance_refusal_shows_searching_then_refusal(page, server_url, chat_stream):
    api = start(page, server_url, chat_stream)
    ask(page, api)
    api.send(page, RETRIEVING)
    assert thinking_text(page) == "Searching documents…"
    refusal = "I don't have a confident answer for that based on the available documents."
    api.send(page, {**FINAL, "answer": refusal, "citations": [], "refusal": True})
    assert thinking_text(page) is None
    assert assistant_bubbles(page) == [refusal]
    assert shadow_eval(page, "s.querySelectorAll('.bubble.refusal').length") == 1


def test_error_final_replaces_the_thinking_bubble(page, server_url, chat_stream):
    api = start(page, server_url, chat_stream)
    ask(page, api)
    api.send(page, RETRIEVING)
    api.send(page, GENERATING)
    api.send(page, {"type": "final", "answer": ERROR_ANSWER, "citations": [], "refusal": False,
                    "escalated": False, "request_id": ""})
    assert thinking_text(page) is None
    assert assistant_bubbles(page) == [ERROR_ANSWER]
    assert not input_disabled(page)


def status(page: Any) -> dict[str, Any]:
    return shadow_eval(
        page, "({text: s.querySelector('.status').textContent,"
              " error: s.querySelector('.status').classList.contains('error')})")


def wait_returned(page: Any) -> None:
    page.wait_for_function(
        "(q) => document.getElementById('rag-widget-root').shadowRoot"
        ".querySelector('.text-input').value === q",
        arg=QUESTION,
    )


@pytest.mark.parametrize("ending", ["cut", "end"], ids=["connection-cut", "ends-without-final"])
def test_broken_stream_removes_the_bubble_and_returns_the_question(
    page, server_url, chat_stream, ending
):
    """AC-12: a stream that breaks before `final` (the connection is cut, or the
    body ends cleanly without it) gives the question back. Nothing is resent."""
    api = start(page, server_url, chat_stream)
    ask(page, api)
    api.send(page, RETRIEVING)
    api.send(page, GENERATING)
    api.cut() if ending == "cut" else api.end()
    wait_returned(page)
    assert thinking_text(page) is None
    assert assistant_bubbles(page) == []
    assert not input_disabled(page)
    assert [m["role"] for m in stored_messages(page)] == ["user"]
    assert status(page)["error"] is True
    page.wait_for_timeout(300)
    assert len(api.sent) == 1, "never resent automatically"


# ── Sources and answer text as it is written (PER-54) ───────────────────────

CHIP = "refund_policy.md — Annual subscriptions"
SOURCES = {"type": "sources", "citations": [CHIP]}


def token(text: str) -> dict[str, Any]:
    return {"type": "token", "text": text}


def streaming_bubble(page: Any) -> dict[str, Any] | None:
    """The answer being written: its bubble's text and HTML and its chips."""
    return shadow_eval(page, """(() => {
        const m = s.querySelector('.message.streaming');
        if (!m) return null;
        const b = m.querySelector('.bubble');
        return {
            thinking: b.classList.contains('thinking'),
            text: b.textContent.trim(),
            html: b.innerHTML,
            chips: [...m.querySelectorAll('.citation-chip')].map(c => c.textContent),
        };
    })()""")


def chips(page: Any) -> list[str]:
    return shadow_eval(page, "[...s.querySelectorAll('.citation-chip')].map(c => c.textContent)")


def wait_for_text(page: Any, text: str) -> None:
    """Tokens are shown on the next animation frame."""
    page.wait_for_function(
        """(t) => document.getElementById('rag-widget-root').shadowRoot
            .querySelector('.message.streaming .bubble:not(.thinking)')?.textContent.trim() === t""",
        arg=text,
    )


def test_chips_then_growing_text_then_final(page, server_url, chat_stream):
    api = start(page, server_url, chat_stream)
    ask(page, api)
    api.send(page, RETRIEVING)
    api.send(page, GENERATING)

    api.send(page, SOURCES)
    assert streaming_bubble(page) == {
        "thinking": True, "text": "Writing answer…",
        "html": "Writing answer…", "chips": [CHIP],
    }, "chips show before any text"
    assert assistant_bubbles(page) == []

    api.send(page, token("Annual plans "))
    wait_for_text(page, "Annual plans")
    api.send(page, token("can be refunded within **30"))
    wait_for_text(page, "Annual plans can be refunded within **30")
    api.send(page, token(" days**."))
    wait_for_text(page, "Annual plans can be refunded within 30 days.")
    bubble = streaming_bubble(page)
    assert "<strong>30 days</strong>" in bubble["html"], "partial text is rendered as Markdown"
    assert bubble["chips"] == [CHIP]
    assert input_disabled(page), "tokens do not end the turn"
    assert stored_messages(page)[-1]["role"] == "user", "nothing streamed is stored"

    # The final message is the truth: it replaces the streamed text and chips.
    final = {**FINAL, "answer": "Annual plans can be refunded within **30 days** of purchase.",
             "citations": [CHIP, "sla.md — Uptime"]}
    api.send(page, final)
    assert streaming_bubble(page) is None
    assert thinking_text(page) is None
    assert assistant_bubbles(page) == ["Annual plans can be refunded within 30 days of purchase."]
    assert chips(page) == [CHIP, "sla.md — Uptime"]
    assert not input_disabled(page)

    messages = stored_messages(page)
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[1]["content"] == final["answer"]
    assert messages[1]["citations"] == final["citations"]
    transcript = page.evaluate("() => sessionStorage.getItem('rag_widget.transcript')")
    assert transcript == f"User: {QUESTION}\nAssistant: {final['answer']}\n"


def test_token_burst_renders_at_most_once_per_frame(page, server_url, chat_stream):
    api = start(page, server_url, chat_stream)
    ask(page, api)
    api.send(page, SOURCES)
    # Count animation frames, and renders of the message list's content.
    page.evaluate("""() => {
        const s = document.getElementById('rag-widget-root').shadowRoot;
        window.__frames = 0;
        window.__renders = 0;
        const tick = () => { window.__frames += 1; requestAnimationFrame(tick); };
        requestAnimationFrame(tick);
        new MutationObserver(() => { window.__renders += 1; }).observe(
            s.querySelector('.messages'), {childList: true, subtree: true, characterData: true});
    }""")
    words = [f"w{i} " for i in range(40)]
    for w in words:
        api.server.chunk(sse(token(w)))  # no wait: they arrive as fast as they can
    wait_for_text(page, "".join(words).strip())
    frames, renders = page.evaluate("() => [window.__frames, window.__renders]")
    assert renders < len(words), "tokens that arrive within one frame are rendered together"
    assert renders <= frames + 1


def test_empty_sources_turn_shows_only_the_refusal(page, server_url, chat_stream):
    api = start(page, server_url, chat_stream)
    ask(page, api)
    api.send(page, RETRIEVING)
    api.send(page, GENERATING)
    refusal = "I don't have a confident answer for that based on the available documents."
    api.send(page, {**FINAL, "answer": refusal, "citations": [], "refusal": True})
    assert streaming_bubble(page) is None
    assert assistant_bubbles(page) == [refusal]
    assert chips(page) == []
    assert shadow_eval(page, "s.querySelectorAll('.bubble.refusal').length") == 1


@pytest.mark.parametrize("ending", ["cut", "end"], ids=["connection-cut", "ends-without-final"])
def test_broken_stream_removes_the_partial_answer(page, server_url, chat_stream, ending):
    """AC-12: chips and text written so far go with the question handed back."""
    api = start(page, server_url, chat_stream)
    ask(page, api)
    api.send(page, RETRIEVING)
    api.send(page, GENERATING)
    api.send(page, SOURCES)
    api.send(page, token("Annual plans can be"))
    wait_for_text(page, "Annual plans can be")

    api.cut() if ending == "cut" else api.end()
    wait_returned(page)
    assert streaming_bubble(page) is None
    assert thinking_text(page) is None
    assert chips(page) == []
    assert assistant_bubbles(page) == []
    assert [m["role"] for m in stored_messages(page)] == ["user"]
    transcript = page.evaluate("() => sessionStorage.getItem('rag_widget.transcript')")
    assert "Annual plans" not in (transcript or "")
    assert status(page)["error"] is True
    page.wait_for_timeout(300)
    assert len(api.sent) == 1, "never resent automatically"

    # The visitor sends it again by hand, and that answer comes through.
    page.locator(INPUT).press("Enter")
    chat_stream.wait_for_requests(page, 2)
    assert api.sent[1]["transcript"] == f"User: {QUESTION}\n", "no duplicate user line"
    api.send(page, FINAL)
    assert assistant_bubbles(page) == ["Annual plans can be refunded within 30 days."]
    assert status(page) == {"text": "Connected", "error": False}


def test_non_200_reply_returns_the_question(page, server_url, chat_stream):
    """A whole error response (here a 500): no event arrived, the question comes
    back with an error status, and nothing is resent."""
    api = start(page, server_url, chat_stream)
    replies: list[str] = []

    def fail(route: Any) -> None:
        replies.append(route.request.url)
        route.fulfill(status=500, content_type="application/json", body='{"detail": "x"}')

    page.route("**/chat/stream", fail)
    page.locator(INPUT).fill(QUESTION)
    page.locator(INPUT).press("Enter")
    wait_returned(page)
    assert thinking_text(page) is None
    assert not input_disabled(page)
    assert status(page)["error"] is True
    page.wait_for_timeout(300)
    assert len(replies) == 1 and api.sent == []


def test_events_split_across_chunks_and_several_in_one_chunk(page, server_url, chat_stream):
    """AC-9: an event shows only once its blank line has arrived, however the
    body is cut into chunks; one chunk may carry several events. Unknown event
    types are ignored, and only the final answer is stored."""
    api = start(page, server_url, chat_stream)
    ask(page, api)

    first = sse(RETRIEVING)
    api.chunk(page, first[:9])           # 'data: {"t' — mid-line
    assert thinking_text(page) == "Thinking"
    api.chunk(page, first[9:-1])         # all but the blank line's newline
    assert thinking_text(page) == "Thinking", "an event ends at its blank line"
    api.chunk(page, first[-1:])
    assert thinking_text(page) == "Searching documents…"

    # One chunk: GENERATING, an unknown event, and the first half of SOURCES
    # cut inside the multi-byte "—" of the chip. (The server escapes non-ASCII
    # today; the widget's reader must not depend on that.)
    raw_sources = f"data: {json.dumps(SOURCES, ensure_ascii=False)}\n\n"
    rest = sse(GENERATING, {"type": "heartbeat"}).encode() + raw_sources.encode()
    cut_at = rest.index("—".encode()) + 1
    api.chunk(page, rest[:cut_at])
    assert thinking_text(page) == "Writing answer…"
    assert chips(page) == []

    # One chunk: the rest of SOURCES and two tokens.
    api.chunk(page, rest[cut_at:] + sse(token("Annual plans "), token("can be")).encode())
    wait_for_text(page, "Annual plans can be")
    assert streaming_bubble(page)["chips"] == [CHIP], "the chip under the bubble, intact"

    # The final event split across two chunks, then the body ends.
    last = sse(token(" refunded."), FINAL)
    api.chunk(page, last[:len(last) // 2])
    assert stored_messages(page)[-1]["role"] == "user", "nothing streamed is stored"
    api.chunk(page, last[len(last) // 2:])
    api.end()
    page.wait_for_function(
        "() => !document.getElementById('rag-widget-root').shadowRoot"
        ".querySelector('.message.streaming')"
    )
    assert assistant_bubbles(page) == ["Annual plans can be refunded within 30 days."]
    assert chips(page) == [CHIP]
    assert not input_disabled(page)
    messages = stored_messages(page)
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[1]["content"] == FINAL["answer"]
    assert status(page) == {"text": "Connected", "error": False}


def test_minimising_mid_stream_still_gets_the_answer(page, server_url, chat_stream):
    """AC-14: the stream is not cancelled when the panel is minimised; the answer
    arrives, is saved and shows the unread dot."""
    api = start(page, server_url, chat_stream)
    ask(page, api)
    api.send(page, RETRIEVING)
    api.send(page, SOURCES)
    api.send(page, token("Annual plans"))
    page.locator("#rag-widget-root .minimise-btn").click()
    assert shadow_eval(page, "s.querySelector('[role=dialog]').hidden") is True

    api.send(page, token(" can be refunded."))
    api.send(page, FINAL)
    api.end()
    page.wait_for_function(
        "() => !document.getElementById('rag-widget-root').shadowRoot"
        ".querySelector('.unread-dot').hidden"
    )
    messages = stored_messages(page)
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[1]["content"] == FINAL["answer"]
    assert len(api.sent) == 1


# Hostile HTML split across tokens, so some partial renders hold half a tag.
HOSTILE = [
    "Hi <img src=x onerr",
    'or="window.__xss=1"> and <scr',
    "ipt>window.__xss=2</script> ",
    '[click](javascript:window.__xss=3) <a href="javascript:window.__xss=4">x</a>',
    ' <svg onload="window.__xss=5"></svg><iframe src="javascript:window.__xss=6">',
]

UNSAFE = r"""(() => {
    const b = s.querySelector('.message.streaming .bubble:not(.thinking)')
        || [...s.querySelectorAll('.message.assistant .bubble')].pop();
    const all = [...b.querySelectorAll('*')];
    return {
        elements: b.querySelectorAll('script, iframe, object, embed').length,
        handlers: all.filter(e => [...e.attributes].some(a => a.name.startsWith('on'))).length,
        jsLinks: all.filter(e => /^\s*javascript:/i.test(e.getAttribute('href') || '')).length,
    };
})()"""
SAFE = {"elements": 0, "handlers": 0, "jsLinks": 0}


def test_partial_markdown_with_hostile_html_stays_sanitized(page, server_url, chat_stream):
    api = start(page, server_url, chat_stream)
    ask(page, api)
    api.send(page, SOURCES)
    text = ""
    for piece in HOSTILE:
        api.send(page, token(piece))
        text += piece
        page.wait_for_timeout(50)  # a few more frames: the render is done
        assert streaming_bubble(page) is not None
        assert shadow_eval(page, UNSAFE) == SAFE, text
        assert page.evaluate("() => window.__xss") is None, text
    api.send(page, {**FINAL, "answer": text})
    assert streaming_bubble(page) is None
    assert shadow_eval(page, UNSAFE) == SAFE
    page.wait_for_timeout(200)  # an image error or load handler would have run by now
    assert page.evaluate("() => window.__xss") is None


def _seed_long_history(page: Any) -> None:
    history = []
    for i in range(12):
        history.append({"role": "user", "content": f"Question {i}?", "citations": [],
                        "refusal": False, "escalated": False})
        history.append({"role": "assistant", "content": f"Answer {i}.\n\n" + "More text. " * 20,
                        "citations": [], "refusal": False, "escalated": False})
    page.add_init_script(
        "if (!sessionStorage.getItem('rag_widget.messages')) "
        f"sessionStorage.setItem('rag_widget.messages', {json.dumps(json.dumps(history))});"
    )


def scroll_state(page: Any) -> dict[str, int]:
    return shadow_eval(page, """(() => {
        const l = s.querySelector('.messages');
        return {top: Math.round(l.scrollTop), height: l.scrollHeight,
                gap: Math.round(l.scrollHeight - l.scrollTop - l.clientHeight)};
    })()""")


def test_stream_follows_the_text_only_when_already_at_the_bottom(page, server_url, chat_stream):
    _seed_long_history(page)
    api = start(page, server_url, chat_stream)
    ask(page, api)
    assert scroll_state(page)["gap"] <= 4, "asking scrolls to the newest message (as today)"

    api.send(page, SOURCES)
    assert scroll_state(page)["gap"] <= 4
    api.send(page, token("".join(f"Line {i} of the answer.\n\n" for i in range(8))))
    wait_for_text(page, "\n".join(f"Line {i} of the answer." for i in range(8)))
    assert scroll_state(page)["gap"] <= 4, "at the bottom: the list follows the text"

    # The reader scrolls up: more text no longer moves the list.
    shadow_eval(page, "s.querySelector('.messages').scrollTop = 0")
    before = scroll_state(page)
    api.send(page, token("More lines.\n\n" * 8))
    page.wait_for_timeout(100)
    after = scroll_state(page)
    assert after["height"] > before["height"], "the text grew"
    assert after["top"] == 0, "scrolled up: the list stays where the reader left it"


# ── Chips stay under the answer while it streams (PER-55; PER-47 AC-12) ─────
# The chips of the answer being written sit after its bubble, in the same
# message, as in a finished answer: they appear under the "Writing answer…"
# bubble, the text grows above them, and they keep their place when `final`
# arrives.

CHIPS = [CHIP, "sla.md — Uptime", "billing.md — Invoices"]
COMPACT = {"width": 1280, "height": 800}
PHONE = {"width": 390, "height": 844}


def chip_layout(page: Any, selector: str) -> dict[str, Any] | None:
    """Order of the message's children, its chips, and where they sit, measured
    from the top of the list's content (so scrolling does not change it)."""
    return shadow_eval(page, f"""(() => {{
        const m = s.querySelector({json.dumps(selector)});
        if (!m) return null;
        const list = s.querySelector('.messages');
        const top0 = list.getBoundingClientRect().top - list.scrollTop;
        const box = el => {{
            const r = el.getBoundingClientRect();
            return {{top: Math.round(r.top - top0), bottom: Math.round(r.bottom - top0),
                     left: Math.round(r.left)}};
        }};
        const bubble = m.querySelector('.bubble');
        const cites = m.querySelector('.citations');
        return {{
            children: [...m.children].map(c => c.className),
            chips: [...m.querySelectorAll('.citation-chip')].map(c => c.textContent),
            bubble: box(bubble),
            citations: cites && box(cites),
            chipBoxes: [...m.querySelectorAll('.citation-chip')].map(box),
            sameCitations: !!(cites && cites.__per55),
        }};
    }})()""")


def tag_citations(page: Any) -> None:
    """Mark the streaming message's chips block, to tell later whether it was re-created."""
    shadow_eval(page, "(s.querySelector('.message.streaming .citations').__per55 = true)")


def assert_chips_under_bubble(layout: dict[str, Any]) -> None:
    assert layout["children"][0].split()[0] == "bubble"
    assert layout["children"][1:] == ["citations"], "one chips block, after the bubble"
    assert layout["citations"]["top"] >= layout["bubble"]["bottom"], "chips sit under the bubble"
    assert all(c["top"] >= layout["bubble"]["bottom"] for c in layout["chipBoxes"])


@pytest.mark.parametrize("viewport", [COMPACT, PHONE], ids=["compact", "phone"])
def test_chips_stay_under_the_growing_bubble_and_keep_their_place(
    page, server_url, chat_stream, viewport
):
    page.set_viewport_size(viewport)
    api = start(page, server_url, chat_stream)
    ask(page, api)
    api.send(page, RETRIEVING)
    api.send(page, GENERATING)

    # The chips appear early, under the still-empty ("Writing answer…") bubble.
    api.send(page, {"type": "sources", "citations": CHIPS})
    layout = chip_layout(page, ".message.streaming")
    assert layout["children"] == ["bubble thinking progress", "citations"]
    assert layout["chips"] == CHIPS
    assert_chips_under_bubble(layout)
    tag_citations(page)

    # Each token grows the bubble above the chips, which move down with it and
    # stay the same block.
    text = ""
    bottoms = []
    for part in ["Annual plans ", "can be refunded within **30 days**.\n\n",
                 "Monthly plans are not refunded.\n\n", "Contact billing for help."]:
        text += part
        api.send(page, token(part))
        page.wait_for_function(
            """(n) => document.getElementById('rag-widget-root').shadowRoot
                .querySelector('.message.streaming .bubble:not(.thinking)')
                ?.textContent.includes(n)""",
            arg=part.replace("**", "").strip(),
        )
        layout = chip_layout(page, ".message.streaming")
        assert layout["children"] == ["bubble", "citations"]
        assert layout["chips"] == CHIPS
        assert layout["sameCitations"], "tokens do not re-create the chips"
        assert_chips_under_bubble(layout)
        bottoms.append(layout["bubble"]["bottom"])
    assert bottoms == sorted(bottoms) and bottoms[-1] > bottoms[0], "the bubble grew"
    streamed = layout

    # `final` with the same answer: the chips keep their position and order.
    api.send(page, {**FINAL, "answer": text, "citations": CHIPS})
    assert streaming_bubble(page) is None
    final = chip_layout(page, ".message.assistant:last-child")
    assert final["children"] == ["bubble", "citations"]
    assert final["chips"] == CHIPS
    assert final["bubble"] == streamed["bubble"], "the bubble does not move"
    assert final["citations"] == streamed["citations"], "the chips do not move"
    assert final["chipBoxes"] == streamed["chipBoxes"]


def test_fallback_turn_shows_chips_under_the_bubble_with_the_final_message(
    page, server_url, chat_stream
):
    api = start(page, server_url, chat_stream)
    ask(page, api)
    api.send(page, RETRIEVING)
    api.send(page, GENERATING)
    assert chips(page) == [], "no sources event: no chips while waiting"
    assert streaming_bubble(page) is None

    api.send(page, {**FINAL, "citations": CHIPS})
    layout = chip_layout(page, ".message.assistant:last-child")
    assert layout["children"] == ["bubble", "citations"]
    assert layout["chips"] == CHIPS
    assert_chips_under_bubble(layout)


def test_empty_sources_refusal_never_shows_chips(page, server_url, chat_stream):
    api = start(page, server_url, chat_stream)
    # Record every chips block ever added to the message list.
    page.evaluate("""() => {
        const s = document.getElementById('rag-widget-root').shadowRoot;
        window.__chipsSeen = 0;
        new MutationObserver(records => {
            for (const r of records) for (const n of r.addedNodes) {
                if (n.nodeType === 1 && (n.matches('.citations, .citation-chip')
                    || n.querySelector('.citations, .citation-chip'))) window.__chipsSeen += 1;
            }
        }).observe(s.querySelector('.messages'), {childList: true, subtree: true});
    }""")
    ask(page, api)
    api.send(page, RETRIEVING)
    api.send(page, GENERATING)
    refusal = "I don't have a confident answer for that based on the available documents."
    api.send(page, {**FINAL, "answer": refusal, "citations": [], "refusal": True})
    assert assistant_bubbles(page) == [refusal]
    assert page.evaluate("() => window.__chipsSeen") == 0, "no chips at any point"
    assert chips(page) == []
