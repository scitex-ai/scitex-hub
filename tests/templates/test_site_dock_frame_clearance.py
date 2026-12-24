#!/usr/bin/env python3
"""Nothing at the end of a page stays under the dock.

The dock floats over the page. On an iPhone it sat on the last lines of a paper
(2026-12-07), and on a wide screen on the last rows of a file list and on the
buttons along FigRecipe's bottom edge (2026-12-24).

A page that scrolls has room after its last line. A full-height app has no end to
scroll to: it opts in with ``stx-dock-clear-frame`` in its manifest's body_class,
and its frame stops above the dock. The dock itself takes no place in the page
(test_site_dock_overlay_contract.py), and nothing uses an ancestor ``:has()``
(test_no_ancestor_has_selectors.py).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from django.conf import settings

ROOT = Path(settings.BASE_DIR)
CSS = "static/shared/css/components/site-dock-frame-clearance.css"
DOCK_TEMPLATE = "templates/global_base_partials/site_dock.html"
LIVE_PAPER_MANIFEST = "apps/workspace/live_paper_app/manifest.json"
MARKER = "stx-dock-clear-frame"
FRAME_SELECTOR = f"html.stx-site-dock body.{MARKER} #main-content"


def _css() -> str:
    source = (ROOT / CSS).read_text(encoding="utf-8")
    return re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)


def _rules() -> list[tuple[str, str]]:
    return [
        (" ".join(sel.split()), body)
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", _css())
    ]


def _body_classes() -> list[str]:
    manifest = json.loads((ROOT / LIVE_PAPER_MANIFEST).read_text(encoding="utf-8"))
    return manifest["body_class"].split()


def _band_token() -> str:
    match = re.search(r"--site-dock-pill-clearance:\s*calc\(([^;]*)\);", _css(), re.S)
    return match.group(1) if match else ""


def _selector_parts(selector: str) -> list[str]:
    return [" ".join(part.split()) for part in selector.split(",")]


def _frame_rule() -> tuple[str, str]:
    return next(
        ((s, b) for s, b in _rules() if FRAME_SELECTOR in _selector_parts(s)),
        ("", ""),
    )


def _frame_body() -> str:
    return _frame_rule()[1]


def test_live_paper_no_longer_declares_the_marker():
    # Arrange: scitex-live-paper >= 0.5.38 measures the dock and launcher and
    # pads its own scrollers clear of them on a phone, so the band only took
    # ~60 px of paper away (2026-12-13: 53% of an iPhone 13 screen with it,
    # 62% without; the page itself does not scroll either way).
    expected = {"live-paper-page"}
    # Act
    classes = set(_body_classes())
    # Assert
    assert (expected <= classes, MARKER in classes) == (True, False)


def test_dock_partial_loads_the_clearance_stylesheet_with_a_cache_buster():
    # Arrange
    link = (
        "{% static 'shared/css/components/site-dock-frame-clearance.css' %}"
        "?v={{ build_id }}"
    )
    # Act
    template = (ROOT / DOCK_TEMPLATE).read_text(encoding="utf-8")
    # Assert
    assert link in template


def test_band_height_covers_pill_gap_and_home_bar_inset():
    # Arrange
    parts = (
        "var(--site-dock-pill-height",
        "var(--site-dock-gap",
        "env(safe-area-inset-bottom",
    )
    # Act
    token = _band_token()
    # Assert
    assert all(part in token for part in parts), token


def test_marked_page_frame_stops_above_the_dock():
    # Arrange
    pattern = r"margin-bottom:\s*var\(--site-dock-room\)"
    # Act
    body = _frame_body()
    # Assert
    assert re.search(pattern, body), body


def test_frame_clearance_moves_the_border_box_edge_not_the_content():
    """Readers size themselves to #main-content's bottom edge; padding leaves
    that edge at the viewport bottom (measured on the dev hub, 2026-12-07)."""
    # Arrange
    padding = re.compile(r"(?<![\w-])padding(?:-bottom)?\s*:")
    # Act
    body = _frame_body()
    # Assert
    assert body and not padding.search(body), body


def test_frame_rule_outranks_the_workspace_pane_margin_reset():
    """workspace-shell.css sets `#pane-module #main-content { margin: 0 }`
    (two ids), which silently beat a one-id rule on the dev hub."""
    # Arrange
    pane_form = f"html.stx-site-dock body.{MARKER} #pane-module #main-content"
    # Act
    parts = _selector_parts(_frame_rule()[0])
    # Assert
    assert pane_form in parts, parts


def test_only_a_marked_page_has_a_shorter_frame():
    # Arrange
    frames = [part for sel, _b in _rules() for part in _selector_parts(sel)]
    # Act
    unmarked = [p for p in frames if "#main-content" in p and f".{MARKER}" not in p]
    # Assert
    assert unmarked == []


def test_no_has_selector():
    # Arrange
    needle = ":has("
    # Act
    css = _css()
    # Assert
    assert needle not in css


@pytest.mark.parametrize(
    ("end", "how"),
    [
        (".site-footer", "padding-bottom"),
        (".browse-container::after", "height"),
        (".hub-browse-container::after", "height"),
        (".settings-page::after", "height"),
        (".settings-container", "padding-bottom"),
        (".create-page", "padding-bottom"),
    ],
)
def test_a_page_that_scrolls_has_room_after_its_last_line(end, how):
    # Arrange
    selector = f"html.stx-site-dock {end}"
    # Act
    bodies = [b for s, b in _rules() if selector in _selector_parts(s)]
    # Assert
    assert any(f"{how}: calc(var(--site-dock-room)" in b for b in bodies)


def test_the_room_holds_on_every_width():
    # Arrange
    css = _css()
    # Act
    narrowed = "@media" in css
    # Assert
    assert narrowed is False


def test_figrecipe_with_its_bottom_buttons_is_marked():
    # Arrange
    manifest = ROOT / "apps/workspace/figrecipe_app/manifest.json"
    # Act
    classes = json.loads(manifest.read_text(encoding="utf-8"))["body_class"].split()
    # Assert
    assert MARKER in classes
