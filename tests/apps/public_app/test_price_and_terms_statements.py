"""What the price page and the privacy policy state, held to what the site does.

Twelve statements were found wrong or missing on 2026-12-25.
"""

import json
import re

import pytest
from django.conf import settings
from django.test import override_settings
from django.urls import reverse
from django.utils import translation

from apps.infra.public_app import legal_v2
from apps.infra.public_app.pricing import PRICING_PATH, published_price_rows
from apps.infra.public_app.pricing_pages import beta_policies, shared_included

FREE_AI = {
    "LEGAL_NAMES_FREE_AI": True,
    "SCITEX_FUNDED_CHAT_ENABLED": True,
    "SCITEX_FUNDED_CHAT_PROVIDER": "groq",
}
PAID = ("subscription-student", "subscription-general")
ENGLISH = re.compile(r"[A-Za-z]{3,} [a-z]{2,} [a-z]{2,}")


@pytest.fixture(autouse=True)
def _japanese_texts(compiled_catalogs):
    """The catalogue as it stands in the repository."""


@pytest.mark.parametrize(
    ("lang", "company"),
    [
        ("ja", "無料メッセージは Groq, Inc.（米国）に送られます。"),
        ("en", "Free messages are sent to Groq, Inc. (United States)."),
    ],
)
def test_the_policy_names_the_company_that_gets_free_messages(lang, company):
    # Arrange
    # Act
    with override_settings(**FREE_AI):
        text = legal_v2.render_markdown_source("privacy", lang)
    # Assert
    assert company in text


def test_naming_the_company_is_off_unless_somebody_turns_it_on():
    # Arrange
    # Act
    named = settings.LEGAL_NAMES_FREE_AI
    # Assert
    assert named is False


@pytest.mark.parametrize(
    ("lang", "offer"),
    [
        ("ja", "お問い合わせに応じてお知らせします。"),
        ("en", "On request to the contact"),
    ],
)
def test_while_it_is_off_the_name_is_only_offered_on_request(lang, offer):
    # Arrange
    off = {**FREE_AI, "LEGAL_NAMES_FREE_AI": False}
    # Act
    with override_settings(**off):
        text = legal_v2.render_markdown_source("privacy", lang)
    # Assert
    assert ("Groq" in text, "ree messages are" in text, offer in text) == (
        False,
        False,
        True,
    )


def test_the_policy_names_no_company_where_there_are_no_free_messages():
    # Arrange
    # Act
    with override_settings(**{**FREE_AI, "SCITEX_FUNDED_CHAT_ENABLED": False}):
        text = legal_v2.render_markdown_source("privacy", "ja")
    # Assert
    assert "Groq" not in text


def test_the_dates_say_which_text_changed_and_when_both_apply():
    # Arrange
    dated = re.compile(r"(?:最終更新日: |は )(2026年\d+月\d+日)")
    # Act
    dates = {
        name: dated.findall(legal_v2.render_markdown_source(name, "ja"))
        for name in legal_v2.DOCUMENTS
    }
    # Assert
    assert dates == {
        "terms": ["2026年12月25日", "2026年12月30日"],
        "privacy": ["2026年12月25日", "2026年12月30日"],
    }


@pytest.mark.parametrize(
    ("lang", "phrases"),
    [
        (
            "en",
            (
                "at least 30 days in advance",
                "announced in advance where reasonably possible; we may also carry out "
                "maintenance without prior notice.",
                "https://status.scitex.ai/",
            ),
        ),
        (
            "ja",
            (
                "少なくとも30日前までに",
                "できる範囲で事前にお知らせします。事前にお知らせせずに行うこともあります。",
                "https://status.scitex.ai/",
            ),
        ),
    ],
)
def test_the_terms_say_when_notice_is_given_and_when_not(lang, phrases):
    # Arrange
    # Act
    text = legal_v2.render_markdown_source("terms", lang)
    # Assert
    assert [phrase for phrase in phrases if phrase not in text] == []


@pytest.mark.parametrize(
    ("lang", "promise", "limit"),
    [
        ("en", "We do not use your data to train AI.", "that company's terms apply."),
        ("ja", "AI の学習に使いません。", "その会社の規約が適用されます。"),
    ],
)
def test_the_promise_on_training_never_stands_without_its_limit(lang, promise, limit):
    # Arrange
    # Act
    text = legal_v2.render_markdown_source("privacy", lang)
    # Assert
    assert limit in text.split(promise, 1)[1][:120]


def test_an_unknown_company_stops_the_page_instead_of_being_left_out():
    # Arrange
    unknown = {**FREE_AI, "SCITEX_FUNDED_CHAT_PROVIDER": "somebody"}
    # Act
    refusal = pytest.raises(KeyError)
    # Assert
    with override_settings(**unknown), refusal:
        legal_v2.legal_facts()


@pytest.mark.parametrize("lang", legal_v2.LANGUAGES)
def test_the_policy_names_the_sign_ins_that_exist(lang):
    # Arrange
    offered = set(settings.SOCIALACCOUNT_PROVIDERS)
    row = "外部サービスでのログイン" if lang == "ja" else "Sign-in with external"
    # Act
    text = legal_v2.render_markdown_source("privacy", lang)
    line = next(part for part in text.splitlines() if row in part)
    # Assert
    assert {n for n in ("google", "orcid", "github") if n in line.lower()} == offered


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_no_page_says_that_an_idle_workspace_is_removed(lang):
    # Arrange: no job does that.
    # Act
    with translation.override(lang):
        said = shared_included(published_price_rows())
    # Assert
    assert [line for line in said if "Idle" in line or "removed" in line] == []


def test_plans_not_on_sale_say_when_their_terms_begin():
    # Arrange
    # Act
    with translation.override("ja"), override_settings(SUBSCRIPTIONS_ENABLED=False):
        notes = [r["terms_note"] for r in published_price_rows() if r["id"] in PAID]
    # Assert
    assert (
        notes
        == ["開始時は、カードが必要です。初月は無料で、いつでも解約できます。"] * 2
    )


def test_soon_is_said_once_for_a_plan_and_not_again_for_its_limit():
    # Arrange
    # Act
    with translation.override("ja"), override_settings(SUBSCRIPTIONS_ENABLED=False):
        said = [
            line
            for line in shared_included(published_price_rows())
            if "月間の利用上限" in line
        ]
    # Assert
    assert said and all(line.count("近日提供") == 1 for line in said)


def test_the_price_page_is_japanese_for_a_reader_of_japanese():
    # Arrange
    rows = json.loads(open(PRICING_PATH, encoding="utf-8").read())["published_prices"]
    # Act
    with translation.override("ja"):
        shown = [translation.gettext(r.get("description") or "-") for r in rows]
        shown += shared_included(published_price_rows()) + list(beta_policies())
    # Assert
    assert [text for text in shown if ENGLISH.search(text)] == []


@pytest.mark.django_db
def test_labs_and_groups_are_asked_to_write_and_see_no_number(client):
    # Arrange
    html = client.get("/pricing/").content.decode()
    # Act
    line = html.split("data-groups-ask>", 1)[1].split("</p>", 1)[0]
    # Assert
    assert (reverse("public_app:contact") in line, re.findall(r"\d", line)) == (
        True,
        [],
    )


# EOF
