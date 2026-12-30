"""The web search texts the operator approved (2026-12-23, uid 3670).

They stand in the current pages and in the rewritten documents that take
effect on 2026-12-30, and the fee is always the one that is charged.
"""

from __future__ import annotations

import copy

import pytest
from django.test import Client

from apps.infra.public_app.legal_v2 import render_markdown_source
from apps.infra.public_app.plan_facts import plan_facts

pytestmark = pytest.mark.django_db

SENT_JA = "AI にウェブ検索をさせると、検索の言葉がこのサービスに送られます"
ASKED_JA = "検索の言葉は、送る前に画面に表示し、確認していただきます"
USE_JA = "第三者に再配布・販売すること、AI の学習に使うことはできません"


def _page(url: str) -> str:
    return Client().get(url).content.decode()


def test_the_fee_is_the_one_that_is_charged(settings):
    # Arrange
    charged = settings.CREDITS["operation_fees_usd"]["web.searches.create"]
    # Act
    stated = plan_facts().search_fee_text
    # Assert
    assert stated == f"USD {charged}"


@pytest.mark.parametrize("text", [SENT_JA, ASKED_JA])
def test_the_new_privacy_policy_says_where_search_words_go(text):
    # Arrange
    document = "privacy"
    # Act
    source = render_markdown_source(document, "ja")
    # Assert
    assert text in source


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_the_new_terms_state_the_search_fee(lang):
    # Arrange
    fee = plan_facts().search_fee_text
    # Act
    source = render_markdown_source("terms", lang)
    # Assert
    assert f" {fee} " in source


def test_the_new_terms_limit_the_use_of_results():
    # Arrange
    document = "terms"
    # Act
    source = render_markdown_source(document, "ja")
    # Assert
    assert USE_JA in source


def test_the_current_privacy_policy_names_the_search_service():
    # Arrange
    url = "/privacy/"
    # Act
    html = _page(url)
    # Assert
    assert "data-privacy-web-search" in html


def test_the_current_terms_limit_the_use_of_results():
    # Arrange
    url = "/terms/"
    # Act
    html = _page(url)
    # Assert
    assert "data-terms-web-search" in html


def test_without_a_search_fee_no_price_is_stated(settings):
    # Arrange
    credits = copy.deepcopy(settings.CREDITS)
    del credits["operation_fees_usd"]["web.searches.create"]
    settings.CREDITS = credits
    # Act
    source = render_markdown_source("terms", "ja")
    # Assert
    assert "成功した検索 1 回につき" not in source
