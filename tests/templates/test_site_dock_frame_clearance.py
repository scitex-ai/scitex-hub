#!/usr/bin/env python3
"""Reading surfaces keep their last lines clear of the phone dock.

Live Paper on an iPhone, 2026-12-07: the minimized dock pill sat over the last
lines of the PDF and over the claim-evidence sheet, and the agent launcher sat
on the page's right edge. The viewer's scrollers are fixed-height frames that
end at the viewport bottom, so scrolling could never bring that text clear.

The fix is opt-in: an app manifest adds ``stx-dock-clear-frame`` to its
body_class; at phone width that page's workspace frame stops above the pill's
band (pill + gap + iOS home-bar inset) and the launcher moves into the band.
Every other page keeps the true-overlay contract
(test_site_dock_overlay_contract.py), and nothing uses an ancestor ``:has()``
(test_no_ancestor_has_selectors.py).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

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


def _phone_block() -> str:
    match = re.search(r"@media\s*\(max-width:\s*768px\)\s*\{(.*)\}\s*$", _css(), re.S)
    return match.group(1) if match else ""


def _phone_rules() -> list[tuple[str, str]]:
    return [
        (" ".join(sel.split()), body)
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", _phone_block())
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
        ((s, b) for s, b in _phone_rules() if FRAME_SELECTOR in _selector_parts(s)),
        ("", ""),
    )


def _frame_body() -> str:
    return _frame_rule()[1]


def _launcher_rules() -> list[tuple[str, str]]:
    return [(s, b) for s, b in _phone_rules() if s.endswith(".site-agent-launcher")]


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


def test_marked_page_frame_stops_above_the_pill_on_phones():
    # Arrange
    pattern = r"margin-bottom:\s*var\(--site-dock-pill-clearance\)"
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


def test_launcher_joins_the_band_only_when_the_dock_is_not_expanded():
    # Arrange: expanded at the bottom, the launcher must stay above the full dock.
    prefix = f"html.stx-site-dock:not(.stx-site-dock-docked) body.{MARKER} "
    # Act
    selectors = [s for s, _b in _launcher_rules()]
    # Assert
    assert selectors == [prefix + ".site-agent-launcher"], selectors


def test_launcher_band_position_includes_the_home_bar_inset():
    # Arrange
    inset = "env(safe-area-inset-bottom"
    # Act
    bodies = [b for _s, b in _launcher_rules()]
    # Assert
    assert bodies and all(inset in b for b in bodies), bodies


def test_every_phone_rule_is_scoped_to_the_marker():
    """Unmarked pages keep the overlay contract: no rule here reaches them."""
    # Arrange
    rules = _phone_rules()
    # Act
    unscoped = [
        part
        for sel, _b in rules
        for part in sel.split(",")
        if f"body.{MARKER}" not in part
    ]
    # Assert
    assert rules and not unscoped, unscoped


def test_no_has_selector():
    # Arrange
    needle = ":has("
    # Act
    css = _css()
    # Assert
    assert needle not in css
