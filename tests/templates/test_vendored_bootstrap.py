#!/usr/bin/env python3
"""Bootstrap comes from our own static files, and each file matches its pinned hash.

Operator 2026-12-13: on his iPhone every page showed "Something on this page
failed to load. Details: bootstrap.min.css" -- the shell loaded Bootstrap from
cdn.jsdelivr.net, which that phone could not reach. The shell now serves the
release files from static/vendor/bootstrap/ (README.md there), and the banner
ignores stylesheets marked optional (fonts, icons;
tests/ts/shared/utils/load-error-banner.test.ts).

No mocks. One assertion per test.
"""

import base64
import hashlib
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
VENDOR = PROJECT_ROOT / "static" / "vendor" / "bootstrap"
PARTIALS = PROJECT_ROOT / "templates" / "global_base_partials"
HEAD_STYLES = PARTIALS / "global_head_styles.html"
LOADER = PROJECT_ROOT / "static" / "shared" / "ts" / "utils" / "bootstrap-loader.ts"


def _sri(path: Path) -> str:
    return (
        "sha384-"
        + base64.b64encode(hashlib.sha384(path.read_bytes()).digest()).decode()
    )


def test_the_shell_links_bootstrap_css_from_our_static_files():
    # Arrange
    head = HEAD_STYLES.read_text()

    # Act
    links = [
        href
        for href in re.findall(r'href="([^"]*bootstrap[^"]*)"', head)
        if ".css" in href
    ]

    # Assert
    assert links == ["{% static 'vendor/bootstrap/bootstrap-5.2.3.min.css' %}"]


def test_the_vendored_css_matches_the_integrity_the_shell_pins():
    # Arrange
    head = HEAD_STYLES.read_text()

    # Act
    pinned = re.search(
        r"bootstrap-5\.2\.3\.min\.css' %\}\"\s+integrity=\"([^\"]+)\"", head
    ).group(1)

    # Assert
    assert pinned == _sri(VENDOR / "bootstrap-5.2.3.min.css")


def test_the_loader_loads_the_vendored_bootstrap_js():
    # Arrange: a fixed path under STATIC_URL, never a URL read from the page.
    loader = LOADER.read_text()

    # Act
    src = re.search(r'script\.src\s*=\s*"([^"]+)"', loader).group(1)

    # Assert
    assert (src, (VENDOR / "bootstrap-5.2.3.bundle.min.js").is_file()) == (
        "/static/vendor/bootstrap/bootstrap-5.2.3.bundle.min.js",
        True,
    )


def test_the_vendored_js_matches_the_integrity_the_loader_pins():
    # Arrange
    loader = LOADER.read_text()

    # Act
    pinned = re.search(r'"(sha384-[A-Za-z0-9+/=]+)"', loader).group(1)

    # Assert
    assert pinned == _sri(VENDOR / "bootstrap-5.2.3.bundle.min.js")


def test_optional_stylesheets_are_marked_so_the_banner_ignores_them():
    # Arrange
    head = HEAD_STYLES.read_text()

    # Act
    cdn_links = re.findall(
        r"<link[^>]*https://(?:fonts\.googleapis|cdnjs)[^>]*>", head, re.S
    )
    stylesheets = [link for link in cdn_links if "stylesheet" in link]
    unmarked = [
        link for link in stylesheets if 'data-stx-resource-role="optional"' not in link
    ]

    # Assert
    assert unmarked == []
