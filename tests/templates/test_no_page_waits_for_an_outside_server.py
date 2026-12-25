"""No page frame waits for a stylesheet or script from another server.

A browser runs no script of a page while a stylesheet is on its way. With cdnjs
or Google Fonts not answering, a Hub page had no file tree and no chat for as
long as one waited (dev, 2026-12-23).
"""

import base64
import hashlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
VENDOR = ROOT / "static" / "vendor"
ICONS = VENDOR / "font-awesome-6.0.0" / "css" / "all.min.css"
FONT = VENDOR / "jetbrains-mono" / "jetbrains-mono.css"
FRAMES = [
    *sorted((ROOT / "templates" / "global_base_partials").rglob("*.html")),
    ROOT / "templates" / "global_base.html",
    *sorted(ROOT.glob("apps/*/*/templates/*/tools/tool_embed_base.html")),
    ROOT / "apps/infra/workspace_app/middleware_site_dock.py",
    ROOT / "apps/infra/workspace_app/middleware_site_content_frame.py",
]
_COMMENTS = re.compile(r"<!--.*?-->|\{#.*?#\}|\{% comment %\}.*?\{% endcomment %\}", re.S)
_WAITS = re.compile(
    r"<link\b(?=[^>]*rel=[\"']stylesheet)[^>]*href=[\"'](?:https?:)?//[^>]*>"
    r"|<script\b(?![^>]*\b(?:async|defer)\b)[^>]*src=[\"'](?:https?:)?//[^>]*>",
    re.S,
)


@pytest.mark.guards(defect="a hanging outside server stopped every page")
@pytest.mark.parametrize("frame", FRAMES, ids=lambda p: p.name)
def test_a_page_frame_waits_only_for_our_own_server(frame):
    # Arrange
    text = _COMMENTS.sub("", frame.read_text(encoding="utf-8"))
    # Act
    waits = _WAITS.findall(text)
    # Assert
    assert waits == []


def test_the_icons_are_the_released_file():
    # Arrange
    released = "9usAa10IRO0HhonpyAIVpjrylPvoDwiPUiKdWk5t3PyolY1cOd4DSE0Ga+ri4AuTroPR5aQvXU9xC6qOPnzFeg=="  # pragma: allowlist secret
    # Act
    ours = base64.b64encode(hashlib.sha512(ICONS.read_bytes()).digest()).decode()
    # Assert
    assert ours == released


@pytest.mark.parametrize("sheet", [ICONS, FONT], ids=lambda p: p.name)
def test_every_font_file_a_stylesheet_names_is_there(sheet):
    # Arrange
    named = set(re.findall(r"url\(([^)]+)\)", sheet.read_text(encoding="utf-8")))
    # Act
    missing = [name for name in named if not (sheet.parent / name).is_file()]
    # Assert
    assert (bool(named), missing) == (True, [])
