"""A name in an example belongs to nobody here."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
#: "e.g., name", "Examples: name, name" and the Japanese for both.
EXAMPLE = re.compile(
    r"(?:e\.g\.|for example|examples?:|\u4f8b\uff1a|\u4f8b:)[^<>\n]{0,60}?(ywatanabe|test-user)", re.I
)


def _texts():
    yield from (ROOT / "templates").rglob("*.html")
    yield from ROOT.glob("apps/*/*/templates/**/*.html")
    yield from ROOT.glob("locale/*/LC_MESSAGES/django.po")


def test_no_example_names_a_person_of_ours():
    # Arrange
    texts = {str(p.relative_to(ROOT)): p.read_text(encoding="utf-8") for p in _texts()}
    # Act
    found = {name: m.group(0) for name, s in texts.items() if (m := EXAMPLE.search(s))}
    # Assert
    assert found == {}


# EOF
