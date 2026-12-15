"""Password generator page: public, generated in the browser, English and Japanese.

The page must never send what it generates. Two static checks hold that: the
page's TypeScript and its template contain no way to reach a server or keep a
value (no fetch, XHR, beacon, socket, storage, console output). The behaviour
itself (no request on generate or copy) is exercised in
tests/ts/tools_app/password-generator.test.ts.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from babel.messages.pofile import read_po
from django.conf import settings
from django.test import Client
from django.urls import reverse

from apps.workspace.tools_app.password import rules
from apps.workspace.tools_app.views.tools_data import get_category_domains

ROOT = Path(__file__).resolve().parents[4]
PAGE = "/apps/tools/generate-password/"
TS_DIR = ROOT / "apps/workspace/tools_app/static/tools_app/ts"
TEMPLATE = (
    ROOT / "apps/workspace/tools_app/templates/tools_app/tools/generate-password.html"
)
VIEWS = ROOT / "apps/workspace/tools_app/views/tools_views.py"
JA_CATALOG = ROOT / "locale/ja/LC_MESSAGES/django.po"

#: Anything that could carry a generated value off the page or keep it.
FORBIDDEN = (
    "fetch(",
    "XMLHttpRequest",
    "sendBeacon",
    "WebSocket",
    "EventSource",
    "localStorage",
    "sessionStorage",
    "indexedDB",
    "document.cookie",
    "console.",
    "postMessage",
    "umami",
    "import(",
)
_TRANS = re.compile(r"""\{%\s*trans\s+(?:"([^"]*)"|'([^']*)')""")


def _html(language="en"):
    client = Client()
    client.cookies[settings.LANGUAGE_COOKIE_NAME] = language
    return client.get(PAGE).content.decode()


def _template_msgids():
    text = TEMPLATE.read_text(encoding="utf-8")
    return [a or b for a, b in _TRANS.findall(text)]


@pytest.mark.django_db
def test_the_page_is_public():
    # Arrange
    client = Client()
    # Act
    response = client.get(PAGE)
    # Assert
    assert response.status_code == 200


def test_the_page_url_is_named():
    # Arrange
    name = "tools_app:tool_generate_password"
    # Act
    url = reverse(name)
    # Assert
    assert url == PAGE


@pytest.mark.django_db
def test_the_embedded_page_is_public():
    # Arrange
    client = Client()
    # Act
    response = client.get(PAGE, {"embed": "1"})
    # Assert
    assert response.status_code == 200


@pytest.mark.django_db
def test_the_page_says_it_generates_in_the_browser():
    # Arrange
    line = "Made in your browser. Nothing is sent or stored."
    # Act
    html = _html()
    # Assert
    assert line in html


@pytest.mark.django_db
def test_the_page_says_the_api_generates_on_the_server():
    # Arrange
    line = "The API makes the password on our server and returns it over HTTPS."
    # Act
    html = _html()
    # Assert
    assert line in html


@pytest.mark.django_db
def test_the_page_shows_a_one_line_curl():
    # Arrange
    command = "curl -X POST http://testserver/api/v1/hub/passwords/generate"
    # Act
    html = _html()
    # Assert
    assert command in html


@pytest.mark.django_db
def test_the_page_carries_the_rule_set_and_no_password():
    # Arrange
    html = _html()
    # Act
    output = re.search(r'<ul id="pwgenOutput"[^>]*>(.*?)</ul>', html, re.S).group(1)
    # Assert
    assert ('id="pwgen-rules"' in html, output.strip()) == (True, "")


@pytest.mark.django_db
def test_the_page_defaults_come_from_the_rule_set():
    # Arrange
    length = rules()["length"]
    # Act
    html = _html()
    field = re.search(r'<input id="pwgenLengthNumber".*?>', html, re.S).group(0)
    # Assert
    assert (
        f'min="{length["min"]}"' in field,
        f'max="{length["max"]}"' in field,
        f'value="{length["default"]}"' in field,
    ) == (True, True, True)


@pytest.mark.django_db
def test_the_page_has_one_primary_action():
    # Arrange
    html = _html()
    # Act
    primary = re.findall(r'class="pwgen-btn primary"', html)
    # Assert
    assert len(primary) == 1


@pytest.mark.django_db
def test_the_page_has_no_form_to_submit():
    # Arrange
    html = _html()
    # Act
    body = html[html.index('id="pwgen"') : html.index('id="pwgen-rules"')]
    # Assert
    assert "<form" not in body


@pytest.mark.parametrize(
    "path", sorted(p.name for p in TS_DIR.glob("*password*.ts")) + ["template"]
)
def test_the_page_code_cannot_send_or_keep_a_value(path):
    # Arrange
    source = TEMPLATE if path == "template" else TS_DIR / path
    text = source.read_text(encoding="utf-8")
    # Act
    found = [word for word in FORBIDDEN if word in text]
    # Assert
    assert found == []


def test_both_page_modules_are_checked():
    # Arrange
    expected = ["_password-core.ts", "password-generator.ts"]
    # Act
    names = sorted(p.name for p in TS_DIR.glob("*password*.ts"))
    # Assert
    assert names == expected


def test_the_generator_uses_the_browser_random_source():
    # Arrange
    core = (TS_DIR / "_password-core.ts").read_text(encoding="utf-8")
    # Act
    sources = ("crypto.getRandomValues" in core, "Math.random" in core)
    # Assert
    assert sources == (True, False)


def test_the_template_loads_only_the_page_script():
    # Arrange
    text = TEMPLATE.read_text(encoding="utf-8")
    # Act
    scripts = re.findall(r"<script|vite_script '([^']+)'", text)
    # Assert
    assert scripts == ["tools_app/password-generator"]


def test_every_page_string_has_a_japanese_translation():
    # Arrange
    with JA_CATALOG.open(encoding="utf-8") as handle:
        catalog = read_po(handle, locale="ja")
    msgids = _template_msgids() + ["Symbols"]
    # Act
    missing = [
        m
        for m in msgids
        if not (entry := catalog.get(m)) or not entry.string or entry.fuzzy
    ]
    # Assert
    assert missing == []


def test_the_page_has_strings_to_translate():
    # Arrange
    expected = {"Password generator", "Copy", "Copied", "Allowed symbols"}
    # Act
    found = set(_template_msgids())
    # Assert
    assert expected <= found


def test_the_view_marks_its_label_for_translation():
    # Arrange
    text = VIEWS.read_text(encoding="utf-8")
    # Act
    marked = '_("Symbols")' in text
    # Assert
    assert marked


@pytest.mark.django_db
def test_the_page_reads_in_japanese(compiled_catalogs):
    # Arrange
    phrases = [
        "パスワード生成",
        "コピー",
        "使用できる記号",
        "紛らわしい文字を除く",
        "記号",
    ]
    # Act
    html = _html("ja")
    # Assert
    assert [p for p in phrases if p not in html] == []


@pytest.mark.django_db
def test_the_page_reads_in_english_by_default(compiled_catalogs):
    # Arrange
    phrases = ["Password generator", "Allowed symbols", "Avoid look-alike characters"]
    # Act
    html = _html()
    # Assert
    assert [p for p in phrases if p not in html] == []


def test_the_tool_is_listed_with_the_developer_tools():
    # Arrange
    domains = get_category_domains("developer")
    # Act
    urls = [tool["bookmarklet_url"] for d in domains for tool in d["tools"]]
    # Assert
    assert PAGE in urls
