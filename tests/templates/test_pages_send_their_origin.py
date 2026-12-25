"""No page tells the browser to hide where its forms come from.

With ``<meta name="referrer" content="no-referrer">`` a browser posts forms with
``Origin: null``, and Django's CSRF check refuses them. This stopped guests,
invitations and, on 2026-12-23, every sign-in with a second factor on scitex.ai.
``same-origin`` keeps the address from other sites just as well.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HIDES_ORIGIN = re.compile(
    r"""<meta[^>]*name=["']referrer["'][^>]*content=["']no-referrer["']""", re.I
)


def _pages():
    for folder in ("templates", "apps"):
        yield from (ROOT / folder).rglob("*.html")


def test_no_template_hides_the_origin_of_its_forms():
    # Arrange
    pages = list(_pages())
    # Act
    hiding = [
        str(page.relative_to(ROOT))
        for page in pages
        if HIDES_ORIGIN.search(page.read_text(encoding="utf-8"))
    ]
    # Assert
    assert hiding == []


def test_the_check_recognises_the_line_that_stopped_the_sign_in():
    # Arrange
    line = '<meta name="referrer" content="no-referrer">'
    # Act
    found = HIDES_ORIGIN.search(line)
    # Assert
    assert found is not None
