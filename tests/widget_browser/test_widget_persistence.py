"""State that survives page changes in one tab (PER-19).

Covers spec acceptance AC-7 (unread dot for an answer that arrives while the
panel is closed), AC-8 (state, corpus and messages come back on a second page;
switching corpus clears messages and transcript), corrupt storage, and "closed
means no requests". Pages are real navigations in one tab; sessionStorage is
never stubbed. See the spec's "State in sessionStorage".
"""
from __future__ import annotations

import json
import re
from typing import Any

from widget_helpers import TOKEN_EXPIRES_AT, ChatRoutes, final, shadow_eval, wait_for_widget

SNIPPET = '<script type="module" src="/widget/rag-widget.js" data-rag-widget></script>'
KEYS = ["session_id", "state", "corpus", "messages", "transcript", "unread"]


class Api:
    """Stubbed token endpoint and chat stream. Answers wait for `reply()` unless
    `auto` is set, so a test can let one arrive while the panel is closed."""

    def __init__(self, page: Any, *, auto: bool = True) -> None:
        self.auto = auto
        self.token_bodies: list[dict[str, Any]] = []
        self.api_calls: list[str] = []
        page.on("request", lambda r: self.api_calls.append(r.url)
                if "/auth/session" in r.url or "/chat" in r.url else None)
        page.on("websocket", lambda ws: self.api_calls.append(ws.url))
        page.route("**/auth/session", self._token)
        self.chat = ChatRoutes(page, self._auto_reply)

    @property
    def sent(self) -> list[dict[str, Any]]:
        return self.chat.sent

    def _token(self, route: Any) -> None:
        self.token_bodies.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"token": "t", "expires_at": TOKEN_EXPIRES_AT}))

    def _auto_reply(self, body: dict[str, Any]) -> list[dict[str, Any]] | None:
        if not self.auto:
            return None  # held until reply()
        return [final(f"Answer to {body['query']}", ["doc.md — Section"])]

    def reply(self, answer: str, citations: list[str] | None = None) -> None:
        self.chat.answer(final(answer, citations))


def second_page(page: Any, server_url: str) -> str:
    url = server_url + "/second.html"
    body = f"<!DOCTYPE html><html><body><h1>Second page</h1>{SNIPPET}</body></html>"
    page.route(url, lambda r: r.fulfill(content_type="text/html", body=body))
    return url


def stored(page: Any) -> dict[str, Any]:
    return page.evaluate(
        "(keys) => Object.fromEntries("
        "keys.map(k => [k, sessionStorage.getItem('rag_widget.' + k)]))",
        KEYS,
    )


def wait_connected(page: Any) -> None:
    page.wait_for_function(
        "() => document.getElementById('rag-widget-root')?.shadowRoot"
        "?.querySelector('.status')?.textContent === 'Connected'"
    )


def ask(page: Any, question: str) -> None:
    before = shadow_eval(page, "s.querySelectorAll('.message.assistant').length")
    page.locator("#rag-widget-root .text-input").fill(question)
    page.locator("#rag-widget-root .text-input").press("Enter")
    page.wait_for_function(
        "(n) => document.getElementById('rag-widget-root').shadowRoot"
        ".querySelectorAll('.message.assistant:not(:has(.thinking))').length > n",
        arg=before,
    )


def conversation(page: Any) -> list[list[Any]]:
    """[role, text, citations] for every message after the greeting."""
    return shadow_eval(
        page,
        "[...s.querySelectorAll('.message')].slice(1).map(m => ["
        " m.classList.contains('user') ? 'user' : 'assistant',"
        " m.querySelector('.bubble').textContent.trim(),"
        " [...m.querySelectorAll('.citation-chip')].map(c => c.textContent)])",
    )


def state(page: Any) -> str:
    return shadow_eval(page, "s.querySelector('.rw').dataset.state")


def dot_visible(page: Any) -> bool:
    return page.locator("#rag-widget-root .unread-dot").is_visible()


# ── AC-7 ────────────────────────────────────────────────────────────────────


def test_persistence_unread_dot_for_answer_while_closed(page, server_url):
    api = Api(page, auto=False)
    page.goto(server_url + "/")
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    wait_connected(page)
    page.locator("#rag-widget-root .text-input").fill("How do refunds work?")
    page.locator("#rag-widget-root .text-input").press("Enter")
    page.locator("#rag-widget-root .minimise-btn").click()
    assert not dot_visible(page)

    api.reply("Within 30 days.")
    page.wait_for_function(
        "() => !document.getElementById('rag-widget-root').shadowRoot"
        ".querySelector('.unread-dot').hidden"
    )
    assert dot_visible(page)
    assert stored(page)["unread"] == "true"
    assert page.locator("#rag-widget-root .launcher").get_attribute("aria-label") == (
        "Open chat (new reply)"
    )

    page.locator("#rag-widget-root .launcher").click()
    assert conversation(page)[-1][:2] == ["assistant", "Within 30 days."]
    assert not dot_visible(page)
    assert stored(page)["unread"] == "false"
    assert page.locator("#rag-widget-root .launcher").get_attribute("aria-label") == "Open chat"


def test_persistence_no_dot_for_answer_while_open(page, server_url):
    Api(page)
    page.goto(server_url + "/")
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    wait_connected(page)
    ask(page, "q1")
    assert not dot_visible(page)
    assert stored(page)["unread"] == "false"


def test_persistence_unread_dot_survives_page_change(page, server_url):
    api = Api(page, auto=False)
    page.goto(server_url + "/")
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    wait_connected(page)
    page.locator("#rag-widget-root .text-input").fill("q1")
    page.locator("#rag-widget-root .text-input").press("Enter")
    page.locator("#rag-widget-root .minimise-btn").click()
    api.reply("a1")
    page.wait_for_function("() => sessionStorage.getItem('rag_widget.unread') === 'true'")

    page.goto(second_page(page, server_url))
    wait_for_widget(page)
    assert state(page) == "closed"
    assert dot_visible(page)
    page.locator("#rag-widget-root .launcher").click()
    assert not dot_visible(page)
    assert conversation(page) == [["user", "q1", []], ["assistant", "a1", []]]


# ── AC-8 ────────────────────────────────────────────────────────────────────


def test_persistence_state_corpus_and_messages_come_back_on_next_page(page, server_url):
    api = Api(page)
    page.goto(server_url + "/")
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    page.locator("#rag-widget-root .corpus-btn[data-corpus=hr_portal]").click()
    wait_connected(page)
    ask(page, "How do I request parental leave?")
    page.locator("#rag-widget-root .size-btn").click()
    before = conversation(page)
    assert before == [
        ["user", "How do I request parental leave?", []],
        ["assistant", "Answer to How do I request parental leave?", ["doc.md — Section"]],
    ]
    session_id = api.token_bodies[0]["session_id"]

    page.goto(second_page(page, server_url))
    wait_for_widget(page)
    assert state(page) == "large"
    assert page.locator("#rag-widget-root [role=dialog]").is_visible()
    # Restoring an open panel does not take focus from the host page.
    assert page.evaluate("document.activeElement === document.body")
    assert shadow_eval(page, "s.querySelector('.corpus-btn.active').dataset.corpus") == "hr_portal"
    assert conversation(page) == before
    assert shadow_eval(page, "s.querySelector('.starter-questions').hidden") is True
    # An open panel connects on page load, with the same session.
    wait_connected(page)
    assert [b["session_id"] for b in api.token_bodies] == [session_id, session_id]

    ask(page, "And adoption leave?")
    assert api.sent[-1] == {
        "query": "And adoption leave?",
        "corpus_id": "hr_portal",
        "transcript": "User: How do I request parental leave?\n"
                      "Assistant: Answer to How do I request parental leave?\n"
                      "User: And adoption leave?\n",
        "session_id": session_id,
    }


def test_persistence_closed_state_makes_no_requests_on_next_page(page, server_url):
    api = Api(page)
    page.goto(server_url + "/")
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    wait_connected(page)
    ask(page, "q1")
    page.locator("#rag-widget-root .minimise-btn").click()
    calls_before = len(api.api_calls)

    page.goto(second_page(page, server_url))
    wait_for_widget(page)
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(500)
    assert state(page) == "closed"
    assert len(api.api_calls) == calls_before, "a closed widget makes no requests"
    # Focus was not taken from the host page.
    assert page.evaluate("document.activeElement === document.body")

    page.locator("#rag-widget-root .launcher").click()
    assert [m[:2] for m in conversation(page)] == [["user", "q1"], ["assistant", "Answer to q1"]]
    wait_connected(page)
    assert len(api.api_calls) > calls_before


def test_persistence_switching_corpus_clears_messages_and_transcript(page, server_url):
    api = Api(page)
    page.goto(server_url + "/")
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    wait_connected(page)
    ask(page, "q1")
    assert len(conversation(page)) == 2

    # Clicking the corpus already in use changes nothing.
    page.locator("#rag-widget-root .corpus-btn[data-corpus=customer_support]").click()
    assert len(conversation(page)) == 2

    page.locator("#rag-widget-root .corpus-btn[data-corpus=internal_it]").click()
    assert conversation(page) == []
    assert shadow_eval(page, "s.querySelector('.starter-questions').hidden") is False
    saved = stored(page)
    assert (saved["messages"], saved["transcript"], saved["corpus"]) == ("[]", "", "internal_it")

    ask(page, "q2")
    assert api.sent[-1] == {"query": "q2", "corpus_id": "internal_it",
                            "session_id": stored(page)["session_id"], "transcript": "User: q2\n"}

    page.goto(second_page(page, server_url))
    wait_for_widget(page)
    assert [m[:2] for m in conversation(page)] == [["user", "q2"], ["assistant", "Answer to q2"]]


def test_persistence_keeps_only_the_last_50_messages(page, server_url):
    Api(page)
    page.goto(server_url + "/")
    seeded = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}",
               "citations": [], "refusal": False, "escalated": False} for i in range(50)]
    page.evaluate(
        "(m) => { sessionStorage.setItem('rag_widget.messages', JSON.stringify(m));"
        " sessionStorage.setItem('rag_widget.state', 'compact'); }",
        seeded,
    )
    page.reload()
    wait_for_widget(page)
    assert len(conversation(page)) == 50
    wait_connected(page)
    ask(page, "q-new")

    kept = json.loads(stored(page)["messages"])
    assert len(kept) == 50
    assert [m["content"] for m in kept[:2]] == ["m2", "m3"]
    assert [m["content"] for m in kept[-2:]] == ["q-new", "Answer to q-new"]


def test_persistence_unanswered_question_goes_back_to_the_input(page, server_url):
    """A question still waiting when the visitor leaves never gets its answer on
    the next page, so it returns to the input instead of showing as sent."""
    Api(page, auto=False)
    page.goto(server_url + "/")
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    wait_connected(page)
    page.locator("#rag-widget-root .text-input").fill("still waiting?")
    page.locator("#rag-widget-root .text-input").press("Enter")
    page.wait_for_function("() => sessionStorage.getItem('rag_widget.transcript') !== ''")

    page.goto(second_page(page, server_url))
    wait_for_widget(page)
    assert conversation(page) == []
    assert shadow_eval(page, "s.querySelector('.text-input').value") == "still waiting?"
    saved = stored(page)
    assert (saved["messages"], saved["transcript"]) == ("[]", "")


# ── Corrupt storage and sanitising ──────────────────────────────────────────


def test_persistence_corrupt_storage_is_discarded_without_error(page, server_url):
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    api = Api(page)
    page.goto(server_url + "/")
    page.evaluate("""() => {
      sessionStorage.setItem('rag_widget.session_id', '../../etc');
      sessionStorage.setItem('rag_widget.state', 'fullscreen');
      sessionStorage.setItem('rag_widget.corpus', 'secret_corpus');
      sessionStorage.setItem('rag_widget.messages', '{"not": "a list"');
      sessionStorage.setItem('rag_widget.unread', 'maybe');
    }""")
    page.reload()
    wait_for_widget(page)
    page.wait_for_timeout(300)

    assert errors == []
    assert state(page) == "closed"
    assert api.api_calls == []
    saved = stored(page)
    assert re.fullmatch(r"[0-9a-f-]{36}", saved["session_id"]), "a new session id is created"
    assert saved["state"] == "closed"
    assert saved["corpus"] is None and saved["messages"] is None, "bad keys are removed"
    assert saved["unread"] == "false"

    page.locator("#rag-widget-root .launcher").click()
    assert shadow_eval(page, "s.querySelector('.corpus-btn.active').dataset.corpus") == (
        "customer_support"
    )
    assert conversation(page) == []
    wait_connected(page)
    assert api.token_bodies[-1]["session_id"] == saved["session_id"]


def test_persistence_malformed_message_items_are_dropped(page, server_url):
    Api(page)
    page.goto(server_url + "/")
    page.evaluate("""() => sessionStorage.setItem('rag_widget.messages', JSON.stringify([
      {role: 'user', content: 'ok question'},
      {role: 'system', content: 'not a chat role'},
      {role: 'assistant', content: 42},
      null,
      {role: 'assistant', content: 'ok answer', citations: ['a.md', 7]},
    ]))""")
    page.reload()
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    assert conversation(page) == [["user", "ok question", []], ["assistant", "ok answer", ["a.md"]]]


def test_persistence_restored_answers_are_sanitised_again(page, server_url):
    Api(page)
    page.goto(server_url + "/")
    page.evaluate("""() => {
      sessionStorage.setItem('rag_widget.state', 'compact');
      sessionStorage.setItem('rag_widget.messages', JSON.stringify([
        {role: 'user', content: '<img src=x onerror="window.__xss=1">'},
        {role: 'assistant',
         content: 'Hi <img src=x onerror="window.__xss=2"><script>window.__xss=3</script>',
         citations: ['<img src=x onerror="window.__xss=4">']},
      ]));
    }""")
    page.reload()
    wait_for_widget(page)
    page.wait_for_timeout(300)

    assert page.evaluate("typeof window.__xss") == "undefined"
    assert shadow_eval(page, "s.querySelector('.message.user img')") is None, "user text is text"
    bubble = "s.querySelectorAll('.message.assistant')[1].querySelector('.bubble')"
    assert shadow_eval(page, f"{bubble}.querySelector('script')") is None
    assert shadow_eval(page, f"{bubble}.querySelector('img').hasAttribute('onerror')") is False
    assert shadow_eval(page, "s.querySelector('.citation-chip img')") is None
    # Only data is stored, never rendered HTML.
    assert "<p>" not in stored(page)["messages"]


def test_persistence_corpus_switch_waits_for_a_pending_answer(page, server_url):
    """A switch would clear the conversation the pending answer belongs to, so
    it is refused until the answer has arrived (review finding on PR #19)."""
    api = Api(page, auto=False)
    page.goto(server_url + "/")
    wait_for_widget(page)
    page.locator("#rag-widget-root .launcher").click()
    wait_connected(page)
    page.locator("#rag-widget-root .text-input").fill("q1")
    page.locator("#rag-widget-root .text-input").press("Enter")
    page.wait_for_function("() => sessionStorage.getItem('rag_widget.transcript') !== ''")

    hr = "#rag-widget-root .corpus-btn[data-corpus=hr_portal]"
    assert page.locator(hr).is_disabled()
    # Even a click that gets past the disabled button changes nothing.
    shadow_eval(page, "(() => { const b = s.querySelector('[data-corpus=hr_portal]');"
                      " b.disabled = false; b.click(); return true; })()")
    assert shadow_eval(page, "s.querySelector('.corpus-btn.active').dataset.corpus") == (
        "customer_support"
    )

    api.reply("a1")
    # The forced click above left the button enabled in the DOM, so wait for
    # the answer itself first.
    page.wait_for_function(
        "() => !document.getElementById('rag-widget-root').shadowRoot"
        ".querySelector('.bubble.thinking')"
    )
    page.wait_for_function(
        "() => !document.getElementById('rag-widget-root').shadowRoot"
        ".querySelector('[data-corpus=hr_portal]').disabled"
    )
    assert [m[:2] for m in conversation(page)] == [["user", "q1"], ["assistant", "a1"]]
    assert stored(page)["corpus"] in (None, "customer_support")

    # Once answered, the switch works and the new conversation starts clean.
    page.locator(hr).click()
    assert conversation(page) == []
    api.auto = True
    ask(page, "q2")
    assert api.sent[-1] == {"query": "q2", "corpus_id": "hr_portal",
                            "session_id": stored(page)["session_id"], "transcript": "User: q2\n"}
