#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The agent pane: switch the AI model at any time, and copy an answer.

Operator 2026-12-16 (Hub AI pane, every page): "why can't I choose the
engine", "selecting text in the pane and copying does not copy", and the pane
showed a working answer next to "AI unavailable · planned AI". This holds, at
1280 px and on a 390 px phone:

* the pane shows one AI line with a switcher filled from the server's list;
  a choice changes the destination the next request names, and is kept;
* the pane never shows the ops-only "planned destination" line;
* an answer can be copied: with its Copy button, and by selecting its text
  and pressing the copy shortcut (the copy event carries the selection).

Run against a server that renders this checkout::

    SCITEX_BASE_URL=http://127.0.0.1:8000 pytest --browser chromium \\
        tests/e2e/playwright/test_agent_pane_switch_and_copy.py

The answer steps send one real chat message per viewport; they run only with
``SCITEX_E2E_ASSISTANT_SEND=1`` (a server with a working AI destination).
"""

from __future__ import annotations

import os

import pytest

from tests.e2e.playwright.conftest import IPHONE_14, SCREENSHOT_DIR, TIMEOUT

PANEL_STATE_KEY = "stx-agent-panel"
CHOICE_KEY = "stx-assistant-destination"
PAGE = "/apps/scholar/"
SHOT_DIR = SCREENSHOT_DIR / "agent-pane-switch-copy"
SEND = os.getenv("SCITEX_E2E_ASSISTANT_SEND", "") == "1"
ANSWER_TIMEOUT_MS = 120_000

VIEWPORTS = {
    "desktop-1280": {"viewport": {"width": 1_280, "height": 800}},
    "phone-390": {
        "viewport": IPHONE_14["viewport"],
        "user_agent": IPHONE_14["user_agent"],
        "device_scale_factor": IPHONE_14["device_scale_factor"],
        "is_mobile": True,
        "has_touch": True,
    },
}

#: The switchers in the pane: their options and values, and the badge's id.
SWITCHER_JS = """() => {
  const selects = [...document.querySelectorAll('[data-ai-destination-select]')];
  const badge = document.getElementById('stx-shell-ai-model-badge');
  return {
    options: selects.map(s => [...s.options].map(o => o.value)),
    values: selects.map(s => s.value),
    badge: badge ? badge.dataset.destinationId || null : null,
    plan: !!document.querySelector('[data-ai-plan]'),
  };
}"""


@pytest.fixture(params=sorted(VIEWPORTS), ids=lambda key: key)
def pane(request, browser, pw_base_url, authenticated_storage_state):
    context = browser.new_context(
        base_url=pw_base_url,
        storage_state=authenticated_storage_state,
        ignore_https_errors=True,
        color_scheme="dark",
        **VIEWPORTS[request.param],
    )
    context.set_default_timeout(TIMEOUT)
    context.grant_permissions(["clipboard-read", "clipboard-write"])
    page = context.new_page()
    response = page.goto(PAGE, wait_until="load")
    assert response is not None and response.status < 400, PAGE
    page.evaluate(
        f"localStorage.setItem('{PANEL_STATE_KEY}', "
        "JSON.stringify({open: true, width: 420, sheet: 'tall'}))"
    )
    page.reload(wait_until="load")
    page.locator("[data-dock-chat-panel]").wait_for(state="visible")
    frame = page.frame_locator("[data-dock-chat-frame]")
    frame.locator("#stx-shell-ai-model-badge[data-destination-id]").wait_for(
        state="attached"
    )
    page.viewport_label = request.param
    yield page, page.locator("[data-dock-chat-frame]").element_handle().content_frame()
    context.close()


def _shoot(page, step: str) -> None:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(SHOT_DIR / f"{page.viewport_label}-{step}.png"))


def test_switcher_lists_the_destinations_and_a_choice_sticks(pane):
    # Arrange
    page, frame = pane
    before = frame.evaluate(SWITCHER_JS)
    choices = before["options"][0] if before["options"] else []
    target = choices[-1] if choices else None

    # Act
    if target and len(choices) > 1:
        frame.locator("[data-ai-destination-select]").first.select_option(target)
    after = frame.evaluate(SWITCHER_JS)
    remembered = frame.evaluate(f"localStorage.getItem('{CHOICE_KEY}')")
    _shoot(page, "switcher")

    # Assert
    switched = len(choices) > 1
    assert (
        before["plan"],
        bool(choices),
        all(options == choices for options in after["options"]),
        after["badge"],
        set(after["values"]),
        remembered if switched else target,
    ) == (False, True, True, target, {target}, target)


@pytest.mark.skipif(not SEND, reason="SCITEX_E2E_ASSISTANT_SEND=1 sends a real message")
def test_an_answer_can_be_copied_by_button_and_by_selection(pane):
    # Arrange
    page, frame = pane
    composer = frame.locator("#chat-welcome-input")
    if not composer.is_visible():
        composer = frame.locator("#stx-shell-ai-input")
    composer.fill("Reply with one short sentence about this page.")
    composer.press("Enter")
    answer = frame.locator(".stx-shell-ai-msg.assistant").last
    answer.locator(".stx-shell-ai-msg-copy").wait_for(timeout=ANSWER_TIMEOUT_MS)
    page.evaluate("navigator.clipboard.writeText('')")

    # Act: the Copy button
    answer.locator(".stx-shell-ai-msg-copy").click()
    copied_by_button = page.evaluate("navigator.clipboard.readText()")
    # Act: select the answer's first paragraph and press the copy shortcut
    frame.evaluate(
        "() => { window.__copied = null; document.addEventListener('copy',"
        " () => { window.__copied = String(getSelection()); }, true); }"
    )
    box = answer.locator(".ai-md-segment").first.bounding_box()
    page.mouse.move(box["x"] + 2, box["y"] + 4)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] - 4, box["y"] + box["height"] - 4, steps=10)
    page.mouse.up()
    page.keyboard.press("ControlOrMeta+c")
    copied_by_selection = frame.evaluate("() => window.__copied")
    _shoot(page, "answer-copied")

    # Assert
    text = answer.locator(".ai-md-segment").first.inner_text().strip()
    assert (
        bool(text),
        text[:20] in copied_by_button,
        bool(copied_by_selection) and copied_by_selection.strip()[:10] in text,
    ) == (True, True, True)
