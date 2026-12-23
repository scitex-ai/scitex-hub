"""A guest invited by a Japanese owner reads the invitation in Japanese."""

import re
from pathlib import Path

import pytest
from django.utils import translation
from django.utils.translation import gettext

PAGES = Path(__file__).resolve().parents[3] / (
    "apps/infra/project_app/templates/project_app/guest"
)
#: ``{% trans "..." %}`` and the text of ``{% blocktrans ... %}``.
WORDS = re.compile(
    r'{% trans "([^"]+)" %}|{% blocktrans[^%]*%}(.+?){% endblocktrans %}', re.S
)


def _texts():
    for page in sorted(PAGES.glob("*.html")):
        for plain, block in WORDS.findall(page.read_text(encoding="utf-8")):
            text = plain or re.sub(r"{{ (\w+) }}", r"%(\1)s", block).replace("\n", "")
            yield pytest.param(text, id=f"{page.stem}-{text[:24]}")


@pytest.mark.parametrize("text", _texts())
def test_the_text_has_a_japanese_translation(text):
    # Arrange
    # Act
    with translation.override("ja"):
        shown = gettext(text)
    # Assert
    assert shown != text
