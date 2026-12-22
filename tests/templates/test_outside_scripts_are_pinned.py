"""A script from an outside server is one exact file: fixed version, checked by hash.

Without them, whoever controls that server (or a new release) runs code in our
users' sessions.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TAG = re.compile(r"<script\b[^>]*?\bsrc=\"(https?://[^\"]+)\"[^>]*>", re.S)
VERSION = re.compile(r"@\d+\.\d+\.\d+/|/ajax/libs/[^/]+/\d+\.\d+(\.\d+)?/")


def _outside_scripts() -> list[tuple[str, str, str]]:
    return [
        (path.relative_to(ROOT).as_posix(), match.group(1), match.group(0))
        for top in ("templates", "apps")
        for path in sorted((ROOT / top).rglob("*.html"))
        for match in TAG.finditer(path.read_text(encoding="utf-8"))
    ]


def test_every_outside_script_names_one_exact_version():
    # Arrange
    scripts = _outside_scripts()
    # Act
    loose = [(where, url) for where, url, _tag in scripts if not VERSION.search(url)]
    # Assert
    assert loose == []


def test_every_outside_script_is_checked_by_its_hash():
    # Arrange
    scripts = _outside_scripts()
    # Act
    unchecked = [
        (where, url)
        for where, url, tag in scripts
        if 'integrity="sha' not in tag or "crossorigin" not in tag
    ]
    # Assert
    assert unchecked == []


def test_the_markdown_tools_show_sanitised_markup_only():
    # Arrange
    pages = [p for p in (ROOT / "apps").rglob("render-md.html")]
    # Act
    raw = [
        p.relative_to(ROOT).as_posix()
        for p in pages
        if re.search(r"innerHTML\s*=\s*(html|marked)", p.read_text(encoding="utf-8"))
    ]
    # Assert
    assert (bool(pages), raw) == (True, [])
