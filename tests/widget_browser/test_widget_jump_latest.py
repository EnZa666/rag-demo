"""The "jump to latest" button (PER-56).

Scrolled up more than about 40 px from the newest message, a round down-arrow
button shows over the bottom of the message list. Clicking it scrolls to the
bottom (smoothly, or instantly under prefers-reduced-motion) and it hides
again; streaming auto-scroll then follows the text once more. It never shows
on an empty chat or a list that does not overflow.

The stream is the scripted one from test_widget_stream.py. The widget's own
modules, React, marked, DOMPurify and sessionStorage are never stubbed.
"""
from __future__ import annotations

from typing import Any

import pytest
from test_widget_stream import (
    COMPACT,
    FINAL,
    PHONE,
    SOURCES,
    _seed_long_history,
    ask,
    scroll_state,
    start,
    token,
    wait_for_text,
)
from widget_helpers import shadow_eval

BUTTON = "#rag-widget-root .jump-latest"
INPUT = "#rag-widget-root .text-input"
LARGE = {"width": 1600, "height": 1000}


def button_hidden(page: Any) -> bool:
    return shadow_eval(page, "s.querySelector('.jump-latest').hidden")


def scroll_up(page: Any, by: int) -> None:
    """Scroll the list `by` px up from the bottom and let the scroll event run."""
    shadow_eval(page, f"""(() => {{
        const l = s.querySelector('.messages');
        l.scrollTop = l.scrollHeight - l.clientHeight - {by};
    }})()""")
    page.wait_for_timeout(50)


def wait_at_bottom(page: Any) -> None:
    page.wait_for_function(
        "() => { const l = document.getElementById('rag-widget-root').shadowRoot"
        ".querySelector('.messages'); return l.scrollHeight - l.scrollTop - l.clientHeight <= 1; }"
    )


def long_chat(page: Any, server_url: str, chat_stream: Any) -> Any:
    """A long restored chat, a question asked (the list is at the bottom)."""
    _seed_long_history(page)
    api = start(page, server_url, chat_stream)
    ask(page, api)
    page.wait_for_timeout(50)
    return api


def test_never_shows_on_an_empty_chat_or_a_list_that_does_not_overflow(
    page, server_url, chat_stream
):
    api = start(page, server_url, chat_stream)
    assert button_hidden(page), "empty chat"
    shadow_eval(page, "s.querySelector('.messages').scrollTop = 10000")
    page.wait_for_timeout(50)
    assert button_hidden(page)
    ask(page, api)
    page.wait_for_timeout(50)
    assert shadow_eval(page, "(l => l.scrollHeight <= l.clientHeight)(s.querySelector('.messages'))")
    assert button_hidden(page), "one short question: the list does not overflow"


def test_hidden_at_the_bottom_and_within_the_threshold(page, server_url, chat_stream):
    long_chat(page, server_url, chat_stream)
    assert scroll_state(page)["gap"] <= 4
    assert button_hidden(page), "at the bottom"
    scroll_up(page, 30)
    assert button_hidden(page), "within ~40 px of the bottom"


def test_shown_after_scrolling_up_and_hidden_again_at_the_bottom(page, server_url, chat_stream):
    long_chat(page, server_url, chat_stream)
    scroll_up(page, 200)
    assert not button_hidden(page), "scrolled up past the threshold"
    assert page.locator(BUTTON).get_attribute("aria-label") == "Jump to latest message"
    assert shadow_eval(page, "s.querySelector('.jump-latest').tagName") == "BUTTON"

    # Back to the bottom without the button (wheel, keys, script: any scroll).
    page.locator("#rag-widget-root .messages").hover()
    page.mouse.wheel(0, 5000)
    wait_at_bottom(page)
    page.wait_for_timeout(50)
    assert button_hidden(page), "scrolled back down by hand"


@pytest.mark.parametrize("motion", ["no-preference", "reduce"])
def test_click_reaches_the_bottom_hides_it_and_restores_auto_scroll(
    page, server_url, chat_stream, motion
):
    page.emulate_media(reduced_motion=motion)
    api = long_chat(page, server_url, chat_stream)
    api.send(page, SOURCES)
    scroll_up(page, 400)
    assert not button_hidden(page)

    page.locator(BUTTON).click()
    if motion == "reduce":
        # Instant: at the bottom as soon as the click is handled.
        assert scroll_state(page)["gap"] <= 1
    wait_at_bottom(page)
    page.wait_for_timeout(50)
    assert button_hidden(page), "at the bottom: the button hides"

    # Auto-scroll during streaming works again.
    api.send(page, token("".join(f"Line {i} of the answer.\n\n" for i in range(12))))
    wait_for_text(page, "\n".join(f"Line {i} of the answer." for i in range(12)))
    page.wait_for_timeout(50)
    assert scroll_state(page)["gap"] <= 4, "the list follows the text again"
    assert button_hidden(page)


def test_click_during_a_stream_follows_text_added_while_scrolling(page, server_url, chat_stream):
    api = long_chat(page, server_url, chat_stream)
    api.send(page, SOURCES)
    scroll_up(page, 1500)
    page.locator(BUTTON).click()
    # Text arrives while the smooth scroll is on its way.
    api.send(page, token("".join(f"Line {i} of the answer.\n\n" for i in range(12))))
    wait_at_bottom(page)
    page.wait_for_timeout(50)
    assert button_hidden(page)


def test_shown_while_streaming_scrolled_up_and_the_list_does_not_jump(
    page, server_url, chat_stream
):
    api = long_chat(page, server_url, chat_stream)
    api.send(page, SOURCES)
    scroll_up(page, 300)
    before = scroll_state(page)
    assert not button_hidden(page)

    api.send(page, token("More lines.\n\n" * 12))
    page.wait_for_timeout(100)
    after = scroll_state(page)
    assert after["height"] > before["height"], "the text grew"
    assert after["top"] == before["top"], "scrolled up: the list stays put"
    assert not button_hidden(page), "the button stays while the answer streams"


def test_keyboard_reaches_and_activates_it_with_a_visible_focus_style(
    page, server_url, chat_stream
):
    api = long_chat(page, server_url, chat_stream)
    api.send(page, FINAL)  # the answer is in: the input takes focus again
    scroll_up(page, 300)
    page.locator(INPUT).focus()
    page.keyboard.press("Shift+Tab")
    assert shadow_eval(page, "s.activeElement?.className") == "jump-latest", \
        "the button comes just before the input in the tab order"
    focus = shadow_eval(page, """(() => {
        const b = s.querySelector('.jump-latest');
        const cs = getComputedStyle(b);
        return {visible: b.matches(':focus-visible'), style: cs.outlineStyle,
                width: parseFloat(cs.outlineWidth)};
    })()""")
    assert focus["visible"] and focus["style"] == "solid" and focus["width"] >= 2

    page.keyboard.press("Enter")
    wait_at_bottom(page)
    page.wait_for_timeout(50)
    assert button_hidden(page)
    assert shadow_eval(page, "s.activeElement?.className") == "text-input", \
        "focus moves on to the input, not lost with the hidden button"


@pytest.mark.parametrize(
    ("viewport", "large"),
    [(COMPACT, False), (LARGE, True), (PHONE, False)],
    ids=["compact", "enlarged", "phone"],
)
def test_sits_above_the_input_at_every_panel_size(page, server_url, chat_stream, viewport, large):
    page.set_viewport_size(viewport)
    long_chat(page, server_url, chat_stream)
    if large:
        page.locator("#rag-widget-root .size-btn").click()
        page.wait_for_function(
            "() => document.getElementById('rag-widget-root').shadowRoot"
            ".querySelector('.rw').dataset.state === 'large'"
        )
    scroll_up(page, 300)
    assert not button_hidden(page)
    boxes = shadow_eval(page, """(() => {
        const r = el => { const b = el.getBoundingClientRect();
            return {top: b.top, bottom: b.bottom, left: b.left, right: b.right}; };
        return {button: r(s.querySelector('.jump-latest')),
                list: r(s.querySelector('.messages')),
                input: r(s.querySelector('.input-area'))};
    })()""")
    button, list_, input_ = boxes["button"], boxes["list"], boxes["input"]
    assert button["bottom"] <= input_["top"], "above the input area (input and Send)"
    assert list_["top"] <= button["top"] and button["bottom"] <= list_["bottom"]
    assert list_["left"] <= button["left"] and button["right"] <= list_["right"]
