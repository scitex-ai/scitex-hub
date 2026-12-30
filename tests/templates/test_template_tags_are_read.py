"""No template prints its own code.

Django reads a tag only when it stands on one line. ``{% include`` broken over
two lines is text to it, and visitors saw it on the history page of a file.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.template.base import Lexer, TokenType

ROOT = Path(__file__).resolve().parents[2]
#: A comment, and a block whose tags are meant as text.
MEANT = re.compile(
    r"\{%\s*(comment|verbatim)\b[^%]*%\}.*?\{%\s*end\1\b[^%]*%\}", re.S
)
#: The beginning of a tag that Django left as text.
LEFT = re.compile(r"\{%|\{\{|\{#")


def _templates():
    yield from (ROOT / "templates").rglob("*.html")
    yield from ROOT.glob("apps/*/*/templates/**/*.html")


def _left_as_text(source: str) -> list[str]:
    tokens = Lexer(MEANT.sub("", source)).tokenize()
    return [
        token.contents[found.start() :][:80]
        for token in tokens
        if token.token_type == TokenType.TEXT
        for found in LEFT.finditer(token.contents)
    ]


def test_no_template_leaves_a_tag_as_text():
    # Arrange
    sources = {
        str(path.relative_to(ROOT)): path.read_text(encoding="utf-8")
        for path in _templates()
    }
    # Act
    left = {name: found for name, s in sources.items() if (found := _left_as_text(s))}
    # Assert
    assert left == {}


@pytest.mark.parametrize(
    "source, count",
    [
        ("{% include\n 'a.html' %}", 1),
        ("{{\n name }}", 1),
        ("{# a note\n over lines #}", 1),
        ("{% include 'a.html' %} {{ name }} {# note #}", 0),
        ("{% comment %}{% include\n 'a.html' %}{% endcomment %}", 0),
        ("{% verbatim %}<code>{{ name }}</code>{% endverbatim %}", 0),
        ("{% verbatim %}{{ a }}{% endverbatim %} {{\n b }} {% verbatim %}{% endverbatim %}", 1),
    ],
)
def test_a_broken_tag_is_found(source, count):
    # Arrange
    text = source
    # Act
    found = _left_as_text(text)
    # Assert
    assert len(found) == count
