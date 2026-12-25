#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""With the agent panel open, the page keeps its full height and the panel talks.

Operator 2026-12-06 (Writer, 1280 px): with the agent panel open "the left
side looks short" and the panel body was empty. Measured on dev at
1280x780, 1440x900, 1920x1080 and 390x844, the page chain itself was
sound (workspace = viewport - header in every case, panel closed or open).
What read as a short workspace was Writer's compilation log opened with
nothing in it: at 45vh of empty, page-coloured panel it looked like the
page stopped at ~59% of the window. The empty panel body was the
conversation frame still loading, with nothing on screen to say so.

So this holds three things, on Writer and on one non-Writer page:

* the page's module column reaches the bottom of the viewport with the
  panel open (beside the page on desktop, as a sheet on a phone);
* the panel shows the conversation's message box once loaded, and says it
  is loading until then (never a blank body);
* on Writer, opening the log before any compile leaves the editor most of
  the window (the log stays compact while it is empty).

Run against a server that renders this checkout::

    SCITEX_BASE_URL=http://127.0.0.1:8000 pytest \
        tests/e2e/playwright/test_agent_panel_layout.py

Writer needs a project the E2E user owns: ``SCITEX_E2E_PROJECT=<owner>/<slug>``.
"""

from __future__ import annotations

import os

import pytest

from tests.e2e.playwright.conftest import IPHONE_14, SCREENSHOT_DIR, TIMEOUT

PROJECT = os.getenv("SCITEX_E2E_PROJECT", "").strip()
PANEL_STATE_KEY = "stx-agent-panel"
SHOT_DIR = SCREENSHOT_DIR / "agent-panel-layout"

#: A subpixel and a 1px border are not a layout break.
TOLERANCE_PX = 2

VIEWPORTS = {
    "desktop-1280": {"viewport": {"width": 1_280, "height": 780}},
    "phone-390": {
        "viewport": IPHONE_14["viewport"],
        "user_agent": IPHONE_14["user_agent"],
        "device_scale_factor": IPHONE_14["device_scale_factor"],
        "is_mobile": True,
        "has_touch": True,
    },
}

PAGES = {
    "writer": "/apps/writer/" + (f"?project={PROJECT}" if PROJECT else ""),
    "scholar": "/apps/scholar/",
}

#: The bottom edge of the page's own module column, and of the viewport.
MODULE_BOTTOM_JS = """() => {
  const el = document.querySelector('#main-content');
  return {bottom: el ? el.getBoundingClientRect().bottom : null, vh: innerHeight};
}"""

#: Whether the conversation in the panel shows a visible message box.
CHAT_INPUT_JS = """() => {
  const frame = document.querySelector('[data-dock-chat-frame]');
  let doc = null;
  try { doc = frame && frame.contentDocument; } catch (e) { return false; }
  if (!doc) return false;
  return [...doc.querySelectorAll('textarea, [contenteditable="true"]')]
    .some(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; });
}"""


@pytest.fixture(params=sorted(VIEWPORTS), ids=lambda key: key)
def panel_page(request, browser, pw_base_url, authenticated_storage_state):
    context = browser.new_context(
        base_url=pw_base_url,
        storage_state=authenticated_storage_state,
        ignore_https_errors=True,
        color_scheme="dark",
        **VIEWPORTS[request.param],
    )
    context.set_default_timeout(TIMEOUT)
    page = context.new_page()
    page.viewport_label = request.param
    yield page
    context.close()


def _open_panel(page) -> None:
    launcher = page.locator("[data-dock-chat-launcher]")
    if launcher.is_visible():
        launcher.click()
    else:
        page.locator("[data-dock-chat-toggle]").first.click()
    page.locator("[data-dock-chat-panel]").wait_for(state="visible")


def _goto(page, name: str) -> None:
    if name == "writer" and not PROJECT:
        pytest.skip("SCITEX_E2E_PROJECT names no project for Writer")
    response = page.goto(PAGES[name], wait_until="load")
    assert response is not None and response.status < 400, PAGES[name]
    page.evaluate(f"localStorage.removeItem('{PANEL_STATE_KEY}')")


def _shoot(page, name: str, step: str) -> None:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(SHOT_DIR / f"{name}-{page.viewport_label}-{step}.png"))


@pytest.mark.parametrize("name", sorted(PAGES))
def test_open_panel_keeps_the_page_full_height(panel_page, name):
    # Arrange
    _goto(panel_page, name)
    # Act
    _open_panel(panel_page)
    panel_page.wait_for_timeout(1_000)
    edge = panel_page.evaluate(MODULE_BOTTOM_JS)
    _shoot(panel_page, name, "open")
    # Assert
    assert edge["bottom"] is not None and edge["bottom"] >= edge["vh"] - TOLERANCE_PX, (
        edge
    )


@pytest.mark.parametrize("name", sorted(PAGES))
def test_open_panel_shows_the_conversation_message_box(panel_page, name):
    # Arrange
    _goto(panel_page, name)
    # Act
    _open_panel(panel_page)
    panel_page.wait_for_function(CHAT_INPUT_JS, timeout=TIMEOUT)
    # Assert
    assert panel_page.evaluate(CHAT_INPUT_JS) is True


def test_panel_says_it_is_loading_until_the_conversation_arrives(
    panel_page, pw_base_url
):
    # Arrange: hold the conversation's document so the loading state is seen.
    held = []
    panel_page.route("**/chat/?embed=1*", lambda route: held.append(route))
    _goto(panel_page, "scholar")
    # Act
    _open_panel(panel_page)
    panel_page.wait_for_timeout(500)
    loading = panel_page.locator("[data-dock-chat-loading]")
    shown_while_held = loading.is_visible()
    for route in held:
        route.continue_()
    panel_page.unroute("**/chat/?embed=1*")
    panel_page.wait_for_function(CHAT_INPUT_JS, timeout=TIMEOUT)
    # Assert
    assert (shown_while_held, loading.is_visible()) == (True, False)


@pytest.fixture
def desktop_writer(browser, pw_base_url, authenticated_storage_state):
    context = browser.new_context(
        base_url=pw_base_url,
        storage_state=authenticated_storage_state,
        ignore_https_errors=True,
        color_scheme="dark",
        **VIEWPORTS["desktop-1280"],
    )
    context.set_default_timeout(TIMEOUT)
    page = context.new_page()
    page.viewport_label = "desktop-1280"
    _goto(page, "writer")
    yield page
    context.close()


def test_an_empty_writer_log_leaves_the_editor_most_of_the_window(desktop_writer):
    # Arrange
    page = desktop_writer
    _open_panel(page)
    log = page.locator("#log-panel")
    if not log.is_visible():
        page.locator("#btn-toggle-log").click()
    log.wait_for(state="visible")
    # Act
    empty = page.locator("#log-content").evaluate("e => e.textContent.trim() === ''")
    height = (log.bounding_box() or {"height": 0})["height"]
    vh = page.viewport_size["height"]
    _shoot(page, "writer", "log-open")
    # Assert: a log with output may be tall; an empty one must stay compact.
    assert (not empty) or height < 0.25 * vh, {"empty": empty, "height": height, "vh": vh}
