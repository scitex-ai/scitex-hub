"""Notes for developers stay in the templates and are not sent to visitors.

On 2026-12-23 the landing page sent 75 HTML comments (settings names, dates of
incidents, a commented-out "Known Issues" banner). Search engines and AI readers
take them as page text. Notes belong in ``{# ... #}`` or ``{% comment %}``.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
#: What a script, a stylesheet or a drawing holds is not a note in the page.
BLOCKS = re.compile(r"<(script|style|svg|textarea|pre)\b.*?</\1\s*>", re.S | re.I)
DJANGO_COMMENTS = re.compile(
    r"\{#[^\n]*?#\}|\{%\s*comment\b[^%]*%\}.*?\{%\s*endcomment\s*%\}", re.S
)
HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)

PUBLIC_PAGES = (
    "/landing/",
    "/auth/signin/",
    "/auth/signup/",
    "/pricing/",
    "/terms/",
    "/privacy/",
    "/apps/store/",
    "/apps/docs/",
)


def _comments(html: str) -> list[str]:
    return HTML_COMMENT.findall(BLOCKS.sub("", html))


def _templates():
    yield from (ROOT / "templates").rglob("*.html")
    yield from ROOT.glob("apps/*/*/templates/**/*.html")


@pytest.mark.django_db
@pytest.mark.parametrize("url", PUBLIC_PAGES)
def test_public_page_opens_for_a_visitor(client, url):
    # Arrange
    expected = 200
    # Act
    response = client.get(url)
    # Assert
    assert response.status_code == expected


@pytest.mark.django_db
@pytest.mark.parametrize("url", PUBLIC_PAGES)
def test_public_page_sends_no_html_comment(client, url):
    # Arrange
    response = client.get(url)
    # Act
    sent = _comments(response.content.decode("utf-8"))
    # Assert
    assert sent == []


def test_no_template_holds_a_multi_line_html_comment():
    # Arrange
    sources = {
        str(path.relative_to(ROOT)): DJANGO_COMMENTS.sub(
            "", path.read_text(encoding="utf-8")
        )
        for path in _templates()
    }
    # Act
    offenders = [
        name
        for name, source in sources.items()
        if any("\n" in comment for comment in _comments(source))
    ]
    # Assert
    assert offenders == []


def test_the_check_recognises_a_note_beside_a_script():
    # Arrange
    html = "<script>/* <!-- kept --> */</script><!-- a\nnote -->"
    # Act
    found = _comments(html)
    # Assert
    assert found == ["<!-- a\nnote -->"]
