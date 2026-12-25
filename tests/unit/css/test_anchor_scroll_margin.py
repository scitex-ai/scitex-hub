"""In-page anchors must clear the sticky site header (scroll-margin-top)."""

import re
from pathlib import Path

CSS = Path(__file__).resolve().parents[3] / "static" / "shared" / "css"


def _read(rel: str) -> str:
    return (CSS / rel).read_text(encoding="utf-8")


def _token_px() -> int:
    match = re.search(
        r"--site-header-height:\s*calc\((\d+)px", _read("primitives/variables.css")
    )
    return int(match.group(1)) if match else -1


def _header_inner_px() -> int:
    match = re.search(
        r"\.global-header-inner\s*\{[^}]*?height:\s*(\d+)px",
        _read("components/header/01-container.css"),
    )
    return int(match.group(1)) if match else -1


def test_header_height_token_is_defined():
    # Arrange
    minimum = 0
    # Act
    token = _token_px()
    # Assert
    assert token > minimum


def test_header_height_token_matches_header_plus_border():
    # Arrange
    border = 1
    # Act
    inner = _header_inner_px()
    # Assert
    assert _token_px() == inner + border


def test_anchor_targets_use_header_offset():
    # Arrange
    pattern = r"\[id\]\s*\{[^}]*scroll-margin-top:\s*var\(--site-header-height"
    # Act
    found = re.search(pattern, _read("layouts/layout.css"))
    # Assert
    assert found is not None
