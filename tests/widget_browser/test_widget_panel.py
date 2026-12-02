"""Panel states of the widget (PER-17): enlarge, shrink, minimise, Esc, phones.

Covers spec acceptance AC-5 (enlarge/shrink keep the corner and messages),
AC-6 (minimise and Esc transitions, focus back to the launcher), AC-9 (phone
viewport) and the panel's accessibility rules. Sizes come from the spec's
"Panel states" table, with the default 20 px offset.
"""
from __future__ import annotations

from typing import Any

import pytest
from widget_helpers import ANSWER, FakeApi, open_and_ask, shadow_eval, wait_for_widget

OFFSET = 20
LAUNCHER_GAP = 72  # 56 px launcher + 16 px between it and the panel

PANEL = "#rag-widget-root [role=dialog]"
LAUNCHER = "#rag-widget-root .launcher"
SIZE_BTN = "#rag-widget-root .size-btn"
MINIMISE_BTN = "#rag-widget-root .minimise-btn"


def load(page: Any, server_url: str) -> FakeApi:
    api = FakeApi(page, ANSWER)
    page.goto(server_url + "/")
    wait_for_widget(page)
    return api


def state(page: Any) -> str:
    return shadow_eval(page, "s.querySelector('.rw').dataset.state")


def focused(page: Any) -> str | None:
    """Class of the focused element inside the widget, if focus is in it."""
    return shadow_eval(page, "s.activeElement && s.activeElement.className")


def box(page: Any, selector: str) -> dict[str, float]:
    b = page.locator(selector).bounding_box()
    assert b is not None, f"{selector} is not rendered"
    return {"x": b["x"], "y": b["y"], "w": b["width"], "h": b["height"],
            "right": b["x"] + b["width"], "bottom": b["y"] + b["height"]}


def messages_html(page: Any) -> str:
    return shadow_eval(page, "s.querySelector('.messages').innerHTML")


# ── AC-5 ────────────────────────────────────────────────────────────────────


def test_panel_enlarge_and_shrink_keep_corner_and_messages(page, server_url):
    api = load(page, server_url)
    vw, vh = 1280, 800
    open_and_ask(page, "What is the refund policy for annual subscriptions?")
    before = messages_html(page)
    assert "Annual plans can be refunded" in before

    compact = box(page, PANEL)
    assert (compact["w"], compact["h"]) == (380, min(600, vh - 2 * OFFSET - LAUNCHER_GAP))
    assert compact["right"] == vw - OFFSET
    assert compact["bottom"] == vh - OFFSET - LAUNCHER_GAP

    page.locator(SIZE_BTN).click()
    assert state(page) == "large"
    large = box(page, PANEL)
    assert large["w"] == min(720, vw - 2 * OFFSET)
    assert large["h"] == min(0.85 * vh, 900)
    # Same corner: the bottom-right edges do not move.
    assert (large["right"], large["bottom"]) == (compact["right"], compact["bottom"])
    assert page.locator(SIZE_BTN).get_attribute("aria-label") == "Shrink chat"
    assert messages_html(page) == before

    page.locator(SIZE_BTN).click()
    assert state(page) == "compact"
    assert box(page, PANEL) == compact
    assert page.locator(SIZE_BTN).get_attribute("aria-label") == "Enlarge chat"
    assert messages_html(page) == before
    # Resizing is a view change only: no new token, no new request.
    assert len(api.token_requests) == 1 and len(api.chat.requests) == 1


def test_panel_sizes_follow_a_short_viewport(page, server_url):
    page.set_viewport_size({"width": 1280, "height": 600})
    load(page, server_url)
    page.locator(LAUNCHER).click()
    assert box(page, PANEL)["h"] == 600 - 2 * OFFSET - LAUNCHER_GAP  # 488 < 600

    page.locator(SIZE_BTN).click()
    large = box(page, PANEL)
    assert large["w"] == 720
    # 85vh (510 px) would push the top off screen here; the panel stays visible.
    assert large["y"] >= 0
    assert large["bottom"] == 600 - OFFSET - LAUNCHER_GAP


# ── AC-6 ────────────────────────────────────────────────────────────────────


def test_panel_minimise_closes_and_returns_focus_to_launcher(page, server_url):
    load(page, server_url)
    page.locator(LAUNCHER).click()
    assert state(page) == "compact" and focused(page) == "text-input"

    page.locator(MINIMISE_BTN).click()
    assert state(page) == "closed"
    assert page.locator(PANEL).is_hidden()
    assert page.locator(LAUNCHER).get_attribute("aria-expanded") == "false"
    assert focused(page) == "launcher"

    # Minimise from large too.
    page.locator(LAUNCHER).click()
    page.locator(SIZE_BTN).click()
    page.locator(MINIMISE_BTN).click()
    assert state(page) == "closed" and focused(page) == "launcher"


def test_panel_esc_steps_down_large_compact_closed(page, server_url):
    load(page, server_url)
    page.locator(LAUNCHER).click()
    page.locator(SIZE_BTN).click()
    assert state(page) == "large"

    page.keyboard.press("Escape")
    assert state(page) == "compact"
    assert page.locator(PANEL).is_visible()

    page.keyboard.press("Escape")
    assert state(page) == "closed"
    assert focused(page) == "launcher"
    assert page.locator(LAUNCHER).get_attribute("aria-expanded") == "false"

    # Esc with the widget closed does nothing.
    page.keyboard.press("Escape")
    assert state(page) == "closed"


def test_panel_ignores_esc_pressed_in_the_host_page(page, server_url):
    load(page, server_url)
    page.locator(LAUNCHER).click()
    page.locator("h1").click()  # focus moves to the host page
    page.keyboard.press("Escape")
    assert state(page) == "compact"


def test_panel_buttons_work_from_the_keyboard(page, server_url):
    load(page, server_url)
    page.locator(LAUNCHER).focus()
    page.keyboard.press("Enter")
    assert state(page) == "compact" and focused(page) == "text-input"

    page.locator(SIZE_BTN).focus()
    page.keyboard.press("Space")
    assert state(page) == "large"
    assert focused(page) == "icon-btn size-btn"  # focus stays on the toggle
    page.keyboard.press("Enter")
    assert state(page) == "compact"

    page.locator(MINIMISE_BTN).focus()
    page.keyboard.press("Enter")
    assert state(page) == "closed" and focused(page) == "launcher"


# ── AC-9 ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("size", [(375, 667), (639, 800)])
def test_panel_fills_phone_viewport(page, server_url, size):
    width, height = size
    page.set_viewport_size({"width": width, "height": height})
    load(page, server_url)
    page.locator(LAUNCHER).click()

    assert box(page, PANEL) == {"x": 0, "y": 0, "w": width, "h": height,
                                "right": width, "bottom": height}
    assert page.locator(SIZE_BTN).is_hidden()
    assert page.locator(LAUNCHER).is_hidden()
    assert focused(page) == "text-input"

    page.locator(MINIMISE_BTN).click()
    assert state(page) == "closed"
    assert page.locator(LAUNCHER).is_visible()
    assert focused(page) == "launcher"


def test_panel_at_640px_is_docked_not_full_screen(page, server_url):
    page.set_viewport_size({"width": 640, "height": 800})
    load(page, server_url)
    page.locator(LAUNCHER).click()
    assert box(page, PANEL)["w"] == 380
    assert page.locator(SIZE_BTN).is_visible()
    assert page.locator(LAUNCHER).is_visible()


# ── Accessibility ───────────────────────────────────────────────────────────


def test_panel_is_a_labelled_dialog_with_labelled_buttons(page, server_url):
    load(page, server_url)
    launcher = page.get_by_role("button", name="Open chat")
    assert launcher.get_attribute("aria-expanded") == "false"
    launcher.click()

    dialog = page.get_by_role("dialog", name="Support")
    assert dialog.is_visible()
    assert launcher.get_attribute("aria-controls") == dialog.get_attribute("id")
    assert launcher.get_attribute("aria-expanded") == "true"
    assert dialog.get_by_role("button", name="Enlarge chat").is_visible()
    assert dialog.get_by_role("button", name="Minimise chat").is_visible()

    # Every button in the widget has an accessible name.
    unnamed = shadow_eval(
        page,
        "[...s.querySelectorAll('button')]"
        ".filter(b => !(b.getAttribute('aria-label') || b.textContent.trim()))"
        ".map(b => b.className)",
    )
    assert unnamed == []


def test_question_input_has_a_name(page, server_url):
    """PER-64: Chrome warns about a form field with neither id nor name."""
    load(page, server_url)
    page.locator(LAUNCHER).click()
    name = page.locator("#rag-widget-root .text-input").get_attribute("name")
    assert name == "question"
