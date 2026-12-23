#!/usr/bin/env python3
"""Source contracts for the agent panel: beside the page, never over it.

Card hub-dock-agent-panel-usability-20261206.
"""

import re
from pathlib import Path

from django.conf import settings

import pytest


def _read(relpath: str) -> str:
    return (Path(settings.BASE_DIR) / relpath).read_text(encoding="utf-8")


def _css(relpath: str) -> str:
    return re.sub(r"/\*.*?\*/", "", _read(relpath), flags=re.DOTALL)


def _rule(css: str, selector: str) -> str:
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", css)
    assert match is not None, f"missing CSS rule for {selector}"
    return match.group(1)


PANEL_CSS = "static/shared/css/components/site-dock-chat.css"
EMBED_CSS = "static/shared/css/components/workspace-chat-embed.css"
LIST_CSS = "static/shared/css/components/page-capabilities.css"
DOCK_HTML = "templates/global_base_partials/site_dock.html"


def test_side_panel_narrows_the_page_from_the_left_by_its_own_width():
    """Operator 2026-12-21: the agent pane sits on the LEFT of the screen."""
    # Arrange
    css = _css(PANEL_CSS)
    # Act
    body = _rule(css, "html.stx-agent-side body")
    # Assert
    assert "margin-left: var(--stx-agent-panel-width)" in body


def test_side_panel_sits_on_the_left_edge_by_default():
    # Arrange
    css = _css(PANEL_CSS)
    # Act
    panel = _rule(css, '.site-dock-chat[data-mode="side"]')
    # Assert
    assert re.search(r"(^|\s|;)left:\s*0;", panel)


def test_panel_markup_names_its_side_once_as_left():
    # Arrange
    html = _read(DOCK_HTML)
    # Act
    sides = re.findall(r'data-side="(\w+)"', html)
    # Assert
    assert sides == ["left"]


def test_launcher_sits_on_the_left_edge_by_default():
    # Arrange
    css = _css(PANEL_CSS)
    # Act
    launcher = _rule(css, ".site-agent-launcher")
    # Assert
    assert re.search(r"(^|\s|;)left:\s*0;", launcher)


def _sheet_launcher_rule() -> tuple[int, str]:
    """The launcher rule inside the narrow-screen media block: (max-width, body)."""
    media = re.search(
        r"@media\s*\(max-width:\s*(\d+)px\)\s*\{\s*\.site-agent-launcher\s*\{([^}]*)\}",
        _css(PANEL_CSS),
    )
    assert media is not None, "missing the sheet-width launcher rule"
    return int(media.group(1)), media.group(2)


def test_launcher_sits_at_the_top_just_under_the_header():
    """Operator 2026-12-22: the opener belongs at the top left, where the pane opens."""
    # Arrange
    css = _css(PANEL_CSS)
    # Act
    launcher = _rule(css, ".site-agent-launcher")
    # Assert
    assert re.search(r"(^|\s|;)top:\s*calc\(var\(--site-header-height", launcher)


def test_launcher_is_not_pinned_to_the_bottom_on_wide_screens():
    # Arrange
    css = _css(PANEL_CSS)
    # Act
    launcher = _rule(css, ".site-agent-launcher")
    # Assert
    assert not re.search(r"(^|\s|;)bottom:", launcher)


def test_launcher_low_rule_starts_where_the_panel_becomes_a_bottom_sheet():
    """Below SIDE_MIN_VIEWPORT the pane is a bottom sheet, so the launcher goes low there."""
    # Arrange
    ts = _read("static/shared/ts/components/_site-dock/agent-panel-state.ts")
    side_min = int(re.search(r"SIDE_MIN_VIEWPORT\s*=\s*(\d+)", ts).group(1))
    # Act
    max_width, _body = _sheet_launcher_rule()
    # Assert
    assert max_width == side_min - 1


def test_launcher_drops_its_top_anchor_where_the_panel_is_a_bottom_sheet():
    # Arrange
    pattern = r"(^|\s|;)top:\s*auto;"
    # Act
    _max_width, body = _sheet_launcher_rule()
    # Assert
    assert re.search(pattern, body)


def test_launcher_stands_in_the_row_of_the_dock_pill_on_narrow_screens():
    """On the edge it lay over the first letters of the page (2026-12-23)."""
    # Arrange
    row = "bottom: calc(var(--site-dock-gap, 10px) + env(safe-area-inset-bottom, 0px))"
    # Act
    _max_width, body = _sheet_launcher_rule()
    # Assert
    assert row in body


def test_launcher_is_a_whole_circle_as_high_as_the_pill_on_narrow_screens():
    # Arrange
    css = _css(PANEL_CSS)
    size = "var(--site-dock-pill-height, 44px)"
    # Act
    rule = _rule(css, ".site-agent-launcher[data-side]")
    # Assert
    assert (
        f" width: {size}" in rule,
        f" height: {size}" in rule,
        "border-radius: 50%" in rule,
    ) == (True, True, True)


def test_launcher_stands_above_the_opened_dock_on_narrow_screens():
    # Arrange
    css = _css(PANEL_CSS)
    # Act
    rule = _rule(css, "html.stx-site-dock-docked .site-agent-launcher")
    # Assert
    assert "bottom: var(--site-dock-scroll-clearance)" in rule


def test_the_end_of_a_scrolling_page_clears_the_pill_and_the_launcher():
    # Arrange
    css = _css(PANEL_CSS)
    ends = ".site-footer .browse-container .settings-container".split()
    # Act
    rule = _rule(css, ",\n  ".join(f"html.stx-site-dock {end}" for end in ends))
    # Assert
    assert "padding-bottom: calc(var(--site-dock-pill-clearance) + 8px)" in rule


def test_dock_centres_on_the_page_beside_the_left_panel():
    # Arrange
    css = _css(PANEL_CSS)
    # Act
    dock = _rule(css, "html.stx-agent-side .site-dock:not(.site-dock--floating)")
    # Assert
    assert "var(--stx-agent-inset-left)" in dock


def test_side_panel_resizes_the_centred_content_frame():
    """The frame is sized from the viewport, so a body margin alone leaves it wide."""
    # Arrange
    css = _css(PANEL_CSS)
    # Act
    root = _rule(css, "html.stx-agent-side")
    # Assert
    assert re.search(
        r"--site-content-max-width:\s*calc\(100vw - var\(--stx-agent-panel-width\)",
        root,
    )


def test_open_header_menu_clears_the_panel_and_the_bottom_dock():
    css = _css(PANEL_CSS)
    # Only a panel on the right stands where the menu opens; with one on the left
    # (the default) the same offset moved the menu away from its button.
    menu = _rule(css, 'html.stx-agent-side[data-agent-side="right"] .mobile-header-menu')
    assert "html.stx-agent-side .mobile-header-menu" not in css
    assert "right: calc(var(--stx-agent-panel-width) + 12px)" in menu
    overlay = _rule(
        css,
        "html.stx-header-menu-open .site-dock,\n"
        "html.stx-agent-sheet.stx-header-menu-open .site-dock-chat",
    )
    assert "visibility: hidden" in overlay


def test_sheet_keeps_the_dock_off_the_composer():
    # Arrange
    css = _css(PANEL_CSS)
    # Act
    lifted = _rule(css, "html.stx-agent-sheet .site-dock:not(.site-dock--floating)")
    hidden = _rule(
        css, "html.stx-agent-sheet-tall .site-dock:not(.site-dock--floating)"
    )
    # Assert
    assert ("--stx-agent-sheet-height" in lifted, "display: none" in hidden) == (
        True,
        True,
    )


def test_panel_markup_carries_the_launcher_resizer_and_page_title_hooks():
    # Arrange
    html = _read(DOCK_HTML)
    hooks = (
        "data-dock-chat-launcher",
        "data-dock-chat-resize",
        "data-dock-chat-title",
        "data-dock-chat-head",
        "data-dock-chat-minimize",
        "data-dock-chat-close",
    )
    # Act
    missing = [hook for hook in hooks if hook not in html]
    # Assert
    assert missing == []


def test_panel_and_launcher_show_the_brand_logo():
    # Arrange
    html = _read(DOCK_HTML)
    # Act
    logos = html.count("scitex_logos/scitex-icons/scitex-icon-navy-inverted.svg")
    # Assert
    assert logos == 2


def test_action_list_beats_the_chat_pane_list_padding():
    """`#pane-chat ul` pads by id with !important; a class selector loses to it."""
    # Arrange
    css = _css(LIST_CSS)
    # Act
    rule = _rule(css, "#pane-chat .page-capabilities-list")
    # Assert
    assert "padding-left: 0 !important" in rule


def test_embedded_pane_ends_at_the_panel_edge_below_the_tab_row():
    """A full-height pane pushed down 32px hid the input toolbar under the edge."""
    # Arrange
    css = _css(EMBED_CSS)
    # Act
    rule = _rule(css, "body.stx-embed #pane-chat .ws-chat-pane")
    # Assert
    assert ("top: 32px" in rule, "height: calc(100% - 32px)" in rule) == (True, True)


def test_the_open_conversation_is_the_only_tab_beside_an_app():
    # Arrange
    css = _css(EMBED_CSS)
    # Act
    others = _rule(css, "body.stx-embed #pane-chat .stx-shell-ai-session-item:not(.active)")
    # Assert
    assert ("display: none" in others, "sessions-list {\n  display: none" in css) == (
        True,
        False,
    )


def test_the_pages_list_gives_way_before_the_conversations_name():
    # Arrange
    css = _css(EMBED_CSS)
    # Act
    page_list = re.search(r"capabilities-tab \{\s*flex-shrink: (\d+)", css)[1]
    conversation = re.search(r"sessions-list \{\s*flex: \d+ (\d+)", css)[1]
    # Assert
    assert int(page_list) > 100 * int(conversation)


def test_the_text_has_the_whole_width_above_the_buttons_beside_an_app():
    # Arrange
    css = _css(EMBED_CSS)
    # Act
    box = _rule(css, "body.stx-embed #pane-chat .stx-shell-ai-input-wrap")
    start = css.index(box)
    text = _rule(css[start:], "body.stx-embed #pane-chat .stx-shell-ai-input")
    # Assert
    assert "flex: 0 0 100%" in text


# EOF


@pytest.mark.parametrize(
    "source",
    [
        "templates/global_base_partials/global_head_styles.html",
        "static/shared/css/components/loading-screen.css",
    ],
)
def test_the_loading_screen_is_light_on_a_light_page(source):
    # Arrange
    styles = _read(source)
    # Act
    light = re.search(
        r'html\[data-theme="light"\] #app-loading-screen \{\s*background: #faf9f7', styles
    )
    # Assert
    assert light is not None


def test_the_loading_screen_does_not_cover_a_page_without_scripts():
    # Arrange
    head = _read("templates/global_base_partials/global_head_styles.html")
    # Act
    fallback = re.search(r"<noscript>(.*?)</noscript>", head, re.DOTALL)
    # Assert
    assert re.search(r"#app-loading-screen\s*\{\s*display:\s*none", fallback[1])
