#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The current (pre-v2) Terms of Use and Privacy Policy pages: English first.

Operator rule 2026-12-16: English first everywhere. The pages served while
LEGAL_PAGES_V2_ENABLED is off open in English for everyone, whatever the
browser or Hub language; the Japanese reference translation is served only on
request (``?lang=ja``) from a switch that lists English (official) first and
日本語（参考訳） second. The "Japanese reference version" note shows only on
the Japanese version. The 特定商取引法 page is not affected.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory, override_settings
from django.utils import translation

from apps.infra.public_app.views.legal import privacy_policy, terms_of_use

PROJECT_ROOT = Path(__file__).resolve().parents[4]
VIEWS = {"terms": terms_of_use, "privacy": privacy_policy}
TITLES = {
    "terms": {"en": "Terms of Use", "ja": "利用規約"},
    "privacy": {"en": "Privacy Policy", "ja": "プライバシーポリシー"},
}


@pytest.fixture(scope="module", autouse=True)
def compiled_catalogs():
    """Compile locale/**/*.po -> .mo (as tests/config/test_release_stage.py does)."""
    script = PROJECT_ROOT / "scripts" / "i18n" / "compile_catalogs.py"
    result = subprocess.run(
        [sys.executable, str(script)], cwd=PROJECT_ROOT, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    translation.trans_real._translations.clear()
    yield


def _get(document: str, query: dict | None = None, **headers) -> str:
    request = RequestFactory().get(f"/{document}/", query or {}, **headers)
    request.user = AnonymousUser()
    return VIEWS[document](request).content.decode()


def _hero_title(html: str) -> str:
    return html.split('class="minimal-hero-title">', 1)[1].split("</h1>", 1)[0]


@pytest.mark.parametrize("document", VIEWS)
@override_settings(LEGAL_PAGES_V2_ENABLED=False)
def test_page_opens_in_english_under_a_japanese_hub_language(document: str) -> None:
    # Arrange
    expected = TITLES[document]["en"]
    # Act
    with translation.override("ja"):
        html = _get(document)
    # Assert
    assert _hero_title(html) == expected


@pytest.mark.parametrize("document", VIEWS)
@override_settings(LEGAL_PAGES_V2_ENABLED=False)
def test_page_opens_in_english_for_a_japanese_browser(document: str) -> None:
    # Arrange
    expected = TITLES[document]["en"]
    # Act
    html = _get(document, HTTP_ACCEPT_LANGUAGE="ja,en;q=0.5")
    # Assert
    assert _hero_title(html) == expected


@pytest.mark.parametrize("document", VIEWS)
@override_settings(LEGAL_PAGES_V2_ENABLED=False)
def test_japanese_is_served_on_request(document: str) -> None:
    # Arrange
    expected = TITLES[document]["ja"]
    # Act
    html = _get(document, {"lang": "ja"})
    # Assert
    assert _hero_title(html) == expected


@pytest.mark.parametrize("document", VIEWS)
@pytest.mark.parametrize("lang", ["en", "ja"])
@override_settings(LEGAL_PAGES_V2_ENABLED=False)
def test_switch_lists_english_before_japanese(document: str, lang: str) -> None:
    # Arrange
    html = _get(document, {"lang": lang})
    # Act
    english = html.find('data-legal-lang="en">English (official)</a>')
    japanese = html.find('data-legal-lang="ja">日本語（参考訳）</a>')
    # Assert
    assert 0 <= english < japanese


@pytest.mark.parametrize("document", VIEWS)
@pytest.mark.parametrize("lang", ["en", "ja"])
@override_settings(LEGAL_PAGES_V2_ENABLED=False)
def test_switch_marks_the_language_shown(document: str, lang: str) -> None:
    # Arrange
    html = _get(document, {"lang": lang})
    # Act
    marked = f'aria-current="page" data-legal-lang="{lang}"' in html
    # Assert
    assert marked


@pytest.mark.parametrize("document", VIEWS)
@override_settings(LEGAL_PAGES_V2_ENABLED=False)
def test_reference_note_is_absent_from_the_english_page(document: str) -> None:
    # Arrange
    marker = "data-legal-ref-note"
    # Act
    html = _get(document)
    # Assert
    assert marker not in html


@pytest.mark.parametrize("document", VIEWS)
@override_settings(LEGAL_PAGES_V2_ENABLED=False)
def test_reference_note_shows_on_the_japanese_page(document: str) -> None:
    # Arrange
    marker = "data-legal-ref-note"
    # Act
    html = _get(document, {"lang": "ja"})
    # Assert
    assert marker in html
