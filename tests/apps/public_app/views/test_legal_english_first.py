#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""English first: the legal pages default to English and the notice is English only.

Operator decision 2026-12-16 (after making English the governing text): English
is the basis; Japanese is extra support because SciTeX is a Japanese company.
These pin:

* the rewritten Terms/Privacy pages open in English for everyone, whatever the
  browser or Hub language; Japanese is served only on request (``?lang=ja``);
* the language switch lists English (official) first, Japanese (reference)
  second, on both language versions;
* the Terms/Privacy change notice is English only: subject, HTML and text.
"""

from __future__ import annotations

import re

import pytest
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory, override_settings
from django.utils import translation

from apps.infra.auth_app.user_notices.registry import NOTICES, render_notice
from apps.infra.public_app import legal_v2
from apps.infra.public_app.views.legal import privacy_upcoming, terms_upcoming

NOTICE = "terms-privacy-2026-12-30"
JAPANESE = re.compile(r"[　-ヿ一-鿿＀-￯]")
VIEWS = [terms_upcoming, privacy_upcoming]


def _request(query: dict | None = None, **headers):
    request = RequestFactory().get("/x/", query or {}, **headers)
    request.user = AnonymousUser()
    return request


# -- default language -----------------------------------------------------------


def test_default_language_is_english() -> None:
    # Arrange
    request = _request()
    # Act
    lang = legal_v2.choose_language(request)
    # Assert
    assert lang == "en"


def test_japanese_hub_language_still_opens_english() -> None:
    # Arrange
    request = _request()
    # Act
    with translation.override("ja"):
        lang = legal_v2.choose_language(request)
    # Assert
    assert lang == "en"


def test_japanese_browser_still_opens_english() -> None:
    # Arrange
    request = _request(HTTP_ACCEPT_LANGUAGE="ja,en;q=0.5")
    # Act
    lang = legal_v2.choose_language(request)
    # Assert
    assert lang == "en"


def test_japanese_is_served_when_asked_for() -> None:
    # Arrange
    request = _request({"lang": "ja"})
    # Act
    lang = legal_v2.choose_language(request)
    # Assert
    assert lang == "ja"


def test_english_is_listed_first() -> None:
    # Arrange
    languages = legal_v2.LANGUAGES
    # Act
    first = languages[0]
    # Assert
    assert first == "en"


@pytest.mark.parametrize("view", VIEWS)
@override_settings(LEGAL_PAGES_V2_ENABLED=False)
def test_page_opens_in_english_under_a_japanese_hub_language(view) -> None:
    # Arrange
    request = _request()
    # Act
    with translation.override("ja"):
        html = view(request).content.decode()
    # Assert
    assert 'lang="en" data-legal-v2=' in html


# -- the language switch --------------------------------------------------------


@pytest.mark.parametrize("view", VIEWS)
@pytest.mark.parametrize("lang", ["en", "ja"])
@override_settings(LEGAL_PAGES_V2_ENABLED=False)
def test_switch_lists_english_before_japanese(view, lang: str) -> None:
    # Arrange
    html = view(_request({"lang": lang})).content.decode()
    # Act
    english = html.find('data-legal-lang="en">English (official)</a>')
    japanese = html.find('data-legal-lang="ja">日本語（参考訳）</a>')
    # Assert
    assert 0 <= english < japanese


@pytest.mark.parametrize("view", VIEWS)
@pytest.mark.parametrize("lang", ["en", "ja"])
@override_settings(LEGAL_PAGES_V2_ENABLED=False)
def test_switch_marks_the_language_shown(view, lang: str) -> None:
    # Arrange
    html = view(_request({"lang": lang})).content.decode()
    # Act
    marked = f'aria-current="page" data-legal-lang="{lang}"' in html
    # Assert
    assert marked


# -- the notice is English only -------------------------------------------------


def test_notice_subject_is_english_only() -> None:
    # Arrange
    subject = NOTICES[NOTICE].subject
    # Act
    japanese = JAPANESE.findall(subject)
    # Assert
    assert japanese == []


@pytest.mark.parametrize("part", ["html", "text"])
def test_notice_body_is_english_only(part: str) -> None:
    # Arrange
    body = getattr(render_notice(NOTICE), part)
    # Act
    japanese = JAPANESE.findall(body)
    # Assert
    assert japanese == []


def test_notice_html_declares_english() -> None:
    # Arrange
    html = render_notice(NOTICE).html
    # Act
    declared = '<html lang="en">' in html
    # Assert
    assert declared


@pytest.mark.parametrize("part", ["html", "text"])
def test_notice_links_open_the_english_pages(part: str) -> None:
    # Arrange
    body = getattr(render_notice(NOTICE), part)
    # Act
    asks_for_japanese = "lang=ja" in body
    # Assert
    assert asks_for_japanese is False
