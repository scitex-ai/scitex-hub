"""The immersive contract: an app's `data-stx-immersive` hides the hub's own chrome.

Live Paper sets the attribute on <html> for its full-screen view and while a
phone reader scrolls the paper down; the hub answers by hiding its global
header, dock and agent launcher. The hub's side is a stylesheet in the shell
bundle, so every page carries it.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CSS = ROOT / "static" / "shared" / "css" / "components" / "host-immersive.css"
BUNDLE = ROOT / "static" / "shared" / "ts" / "head-styles-shell.ts"


def _hidden_selectors() -> set[str]:
    text = re.sub(r"/\*.*?\*/", "", CSS.read_text(encoding="utf-8"), flags=re.S)
    rule = re.search(r"([^{}]+)\{[^}]*display:\s*none\s*!important", text)
    if not rule:
        return set()
    return {
        part.strip().removeprefix(":root[data-stx-immersive]").strip()
        for part in rule.group(1).split(",")
        if part.strip().startswith(":root[data-stx-immersive]")
    }


def test_immersive_hides_the_header_dock_and_launcher():
    # Arrange
    chrome = {".global-header", ".site-dock", ".site-agent-launcher"}
    # Act
    hidden = _hidden_selectors()
    # Assert
    assert chrome <= hidden


def test_every_page_carries_the_immersive_stylesheet():
    # Arrange
    entry = 'import "/static/shared/css/components/host-immersive.css";'
    # Act
    bundle = BUNDLE.read_text(encoding="utf-8")
    # Assert
    assert entry in bundle
