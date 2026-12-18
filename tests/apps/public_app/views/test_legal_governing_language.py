#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""English governs the Terms of Use and the Privacy Policy; Japanese is a reference.

Operator decision 2026-12-16 ("1a"): the English text of the rewritten Terms
and Privacy Policy is the governing (正本) version and the Japanese text is a
reference translation (参考訳). These pin that every surface says the same:

* each document, in both languages, carries an explicit governing-language
  clause (English prevails on any conflict) and an intro that agrees with it;
* no document still says that Japanese governs;
* the page's language switch labels English "official" and Japanese "参考訳";
* the change notice mail says the same;
* governing law (Japan) and jurisdiction (Shizuoka) are unchanged;
* the 特定商取引法 disclosure keeps its Japanese page as the binding one.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory, override_settings

from apps.infra.auth_app.user_notices.registry import render_notice
from apps.infra.public_app import legal_v2
from apps.infra.public_app.views.legal import privacy_upcoming, terms_upcoming

TOKUSHOHO_EN_TEMPLATE = (
    Path(legal_v2.__file__).resolve().parent
    / "templates/public_app/legal/tokushoho_en.html"
)

CASES = [(doc, lang) for doc in legal_v2.DOCUMENTS for lang in legal_v2.LANGUAGES]
CLAUSE_ANCHOR = "{#governing-language}"
PREVAILS = {"en": "the English version prevails", "ja": "英語版が優先します"}
INTRO = {"en": "English version of th", "ja": "英語版を正本とし"}
JAPANESE_GOVERNS = (
    "日本語版を正本",
    "Japanese version of these Terms is the governing",
    "Japanese version of this Policy is the governing",
)
NOTICE = "terms-privacy-2026-12-30"


def _source(document: str, lang: str) -> str:
    return legal_v2.render_markdown_source(document, lang)


def _clause(document: str, lang: str) -> str:
    return _source(document, lang).split(CLAUSE_ANCHOR, 1)[1].split("\n## ", 1)[0]


def _page(view, lang: str) -> str:
    request = RequestFactory().get("/x/", {"lang": lang})
    request.user = AnonymousUser()
    return view(request).content.decode()


# -- the documents --------------------------------------------------------------


@pytest.mark.parametrize(("document", "lang"), CASES)
def test_document_has_a_governing_language_clause(document: str, lang: str) -> None:
    # Arrange
    source = _source(document, lang)
    # Act
    has_clause = CLAUSE_ANCHOR in source
    # Assert
    assert has_clause


@pytest.mark.parametrize(("document", "lang"), CASES)
def test_governing_language_clause_says_english_prevails(
    document: str, lang: str
) -> None:
    # Arrange
    expected = PREVAILS[lang]
    # Act
    clause = _clause(document, lang)
    # Assert
    assert expected in clause


@pytest.mark.parametrize(("document", "lang"), CASES)
def test_intro_names_english_as_the_governing_version(document: str, lang: str) -> None:
    # Arrange
    intro = _source(document, lang).split("\n## ", 1)[0]
    # Act
    found = INTRO[lang] in intro
    # Assert
    assert found


@pytest.mark.parametrize(("document", "lang"), CASES)
def test_no_document_says_japanese_governs(document: str, lang: str) -> None:
    # Arrange
    source = _source(document, lang)
    # Act
    leftovers = [phrase for phrase in JAPANESE_GOVERNS if phrase in source]
    # Assert
    assert leftovers == []


@pytest.mark.parametrize(
    ("lang", "expected"),
    [
        ("en", "governed by and construed in accordance with the laws of Japan"),
        ("ja", "日本法に準拠し"),
    ],
)
def test_governing_law_is_still_japanese_law(lang: str, expected: str) -> None:
    # Arrange
    source = _source("terms", lang)
    # Act
    found = expected in source
    # Assert
    assert found


@pytest.mark.parametrize(
    ("lang", "expected"), [("en", "Shizuoka"), ("ja", "静岡地方裁判所")]
)
def test_jurisdiction_is_still_shizuoka(lang: str, expected: str) -> None:
    # Arrange
    source = _source("terms", lang)
    # Act
    found = expected in source
    # Assert
    assert found


# -- the page's language switch -------------------------------------------------


@pytest.mark.parametrize("view", [terms_upcoming, privacy_upcoming])
@override_settings(LEGAL_PAGES_V2_ENABLED=False)
def test_japanese_page_links_english_as_official(view) -> None:
    # Arrange
    label = 'data-legal-lang="en">English (official)</a>'
    # Act
    html = _page(view, "ja")
    # Assert
    assert label in html


@pytest.mark.parametrize("view", [terms_upcoming, privacy_upcoming])
@override_settings(LEGAL_PAGES_V2_ENABLED=False)
def test_english_page_links_japanese_as_reference(view) -> None:
    # Arrange
    label = 'data-legal-lang="ja">日本語（参考訳）</a>'
    # Act
    html = _page(view, "en")
    # Assert
    assert label in html


@pytest.mark.parametrize("view", [terms_upcoming, privacy_upcoming])
@override_settings(LEGAL_PAGES_V2_ENABLED=False)
def test_page_never_labels_japanese_as_governing(view) -> None:
    # Arrange
    forbidden = "日本語（正本）"
    # Act
    html = _page(view, "en")
    # Assert
    assert forbidden not in html


# -- the notice -----------------------------------------------------------------


@pytest.mark.parametrize("part", ["html", "text"])
@pytest.mark.parametrize(
    "phrase",
    ["The English text governs", "a Japanese reference translation is available"],
)
def test_notice_says_english_governs(part: str, phrase: str) -> None:
    # Arrange
    rendered = render_notice(NOTICE)
    # Act
    body = getattr(rendered, part)
    # Assert
    assert phrase in body


@pytest.mark.parametrize("part", ["html", "text"])
def test_notice_never_says_japanese_governs(part: str) -> None:
    # Arrange
    rendered = render_notice(NOTICE)
    # Act
    body = getattr(rendered, part)
    # Assert
    assert ("日本語版が正本" in body, "Japanese text governs" in body) == (False, False)


# -- the 特定商取引法 disclosure keeps Japanese as binding -----------------------


def test_tokushoho_english_page_still_points_to_the_binding_japanese_page() -> None:
    """Read from the template: the view fetches a live FX rate."""
    # Arrange
    template = TOKUSHOHO_EN_TEMPLATE
    # Act
    source = template.read_text(encoding="utf-8")
    # Assert
    assert "日本語版（正本）" in source
