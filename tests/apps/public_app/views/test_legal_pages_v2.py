"""The rewritten Terms of Use and Privacy Policy, behind LEGAL_PAGES_V2_ENABLED.

What these pin:

* the setting is OFF by default, and while it is off visitors get the current
  pages; only staff can preview the new text (``?preview=v2``);
* with it on, both documents render in English (governing) and Japanese with
  nothing left unrendered, and name the operating company from the same
  settings as the 特商法 page;
* every figure is read from its owner: changing the owner changes the page
  (the free budget, the keyless limit, a paid plan's price);
* the substance the rewrite exists for: scripts and agents are welcome (the old
  "no automated or non-human access" clauses are gone), the liability clause
  never excludes intent or gross negligence, and the Privacy Policy names the
  processors and the foreign country its data goes to.
"""

from __future__ import annotations

import copy

import pytest
from django.conf import settings
from django.contrib.auth.models import AnonymousUser, User
from django.test import RequestFactory, override_settings

from apps.infra.public_app import legal_v2
from apps.infra.public_app.pricing import load_pricing
from apps.infra.public_app.views.legal import (
    _render_legal_v2,
    privacy_policy,
    terms_of_use,
)

VIEWS = {"terms": terms_of_use, "privacy": privacy_policy}
CASES = [(doc, lang) for doc in legal_v2.DOCUMENTS for lang in legal_v2.LANGUAGES]


def _get(document: str, *, query: str = "", user=None) -> str:
    request = RequestFactory().get(f"/{document}/{query}")
    request.user = user if user is not None else AnonymousUser()
    return VIEWS[document](request).content.decode()


def _body(html: str) -> str:
    """The document body only (after the v2 marker); '' when it is absent."""
    return html.split('data-legal-v2="', 1)[1] if 'data-legal-v2="' in html else ""


def _staff() -> User:
    return User(username="staff-reviewer", is_staff=True)


def _section(text: str, anchor: str) -> str:
    return text.split("{#" + anchor + "}", 1)[1].split("\n## ", 1)[0]


# -- the switch ---------------------------------------------------------------


def test_setting_is_off_by_default() -> None:
    # Arrange
    configured = settings.LEGAL_PAGES_V2_ENABLED
    # Act
    is_on = bool(configured)
    # Assert
    assert is_on is False


@pytest.mark.parametrize("document", legal_v2.DOCUMENTS)
def test_off_serves_the_current_page(document: str) -> None:
    # Arrange
    query = ""
    # Act
    html = _get(document, query=query)
    # Assert
    assert "data-legal-v2" not in html


@pytest.mark.parametrize("document", legal_v2.DOCUMENTS)
def test_visitors_cannot_preview_while_off(document: str) -> None:
    # Arrange
    query = "?preview=v2"
    # Act
    html = _get(document, query=query)
    # Assert
    assert "data-legal-v2" not in html


def test_staff_preview_requests_the_new_text() -> None:
    # Arrange
    request = RequestFactory().get("/terms/?preview=v2")
    request.user = _staff()
    # Act
    requested = legal_v2.v2_requested(request)
    # Assert
    assert requested is True


@pytest.mark.parametrize("document", legal_v2.DOCUMENTS)
def test_new_text_is_labelled_as_a_preview_while_off(document: str) -> None:
    # Arrange
    request = RequestFactory().get(f"/{document}/?preview=v2")
    request.user = AnonymousUser()
    # Act
    html = _render_legal_v2(request, document).content.decode()
    # Assert
    assert "data-legal-preview" in html


# -- rendering with the switch on ---------------------------------------------


@override_settings(LEGAL_PAGES_V2_ENABLED=True)
@pytest.mark.parametrize(("document", "lang"), CASES)
def test_on_serves_the_document_in_the_requested_language(document, lang) -> None:
    # Arrange
    query = f"?lang={lang}"
    # Act
    html = _get(document, query=query)
    # Assert
    assert f'lang="{lang}" data-legal-v2="{document}"' in html


@override_settings(LEGAL_PAGES_V2_ENABLED=True)
@pytest.mark.parametrize(("document", "lang"), CASES)
def test_on_leaves_no_template_syntax_unrendered(document, lang) -> None:
    # Arrange
    query = f"?lang={lang}"
    # Act
    body = _body(_get(document, query=query))
    # Assert
    assert body and "{{" not in body and "{%" not in body


@override_settings(LEGAL_PAGES_V2_ENABLED=True)
@pytest.mark.parametrize(("document", "lang"), CASES)
def test_on_names_the_operating_company_from_settings(document, lang) -> None:
    # Arrange
    company = [
        settings.COMPANY_NAME,
        settings.COMPANY_REPRESENTATIVE,
        settings.COMPANY_ADDRESS,
        settings.COMPANY_CONTACT_EMAIL,
    ]
    # Act
    body = _body(_get(document, query=f"?lang={lang}"))
    # Assert
    assert [value for value in company if not value or value not in body] == []


# -- figures come from their owners -------------------------------------------


@pytest.mark.parametrize("lang", legal_v2.LANGUAGES)
def test_terms_state_every_catalog_figure(lang: str) -> None:
    # Arrange
    facts = legal_v2.legal_facts()
    expected = [facts["free_budget"], f"{facts['free']['storage_gb']} GB"]
    expected += facts["packs"]
    for plan in facts["paid_plans"]:
        expected += [plan["name"], plan["price"], plan["credit"]]
        expected += [plan["cap_default"], plan["cap_max"]]
    # Act
    text = legal_v2.render_markdown_source("terms", lang, facts)
    # Assert
    assert [value for value in expected if value not in text] == []


def test_free_budget_follows_credits_setting() -> None:
    # Arrange
    credits = dict(settings.CREDITS, free_usage_cap_usd="77")
    # Act
    with override_settings(CREDITS=credits):
        text = legal_v2.render_markdown_source("terms", "en")
    # Assert
    assert "monthly limit of USD 77" in text


def test_keyless_limit_follows_rate_bucket_setting() -> None:
    # Arrange
    buckets = copy.deepcopy(settings.SCITEX_API_RATE_BUCKETS)
    buckets["public"]["per_minute"] = 13
    # Act
    with override_settings(SCITEX_API_RATE_BUCKETS=buckets):
        text = legal_v2.render_markdown_source("terms", "en")
    # Assert
    assert "13 per minute" in text


def test_paid_plan_price_follows_the_catalog() -> None:
    # Arrange
    catalog = load_pricing()
    for row in catalog["published_prices"]:
        if row["id"] == legal_v2.PAID_PLAN_IDS[0]:
            row["amount"] = 123
    facts = legal_v2.legal_facts(catalog)
    # Act
    text = legal_v2.render_markdown_source("terms", "en", facts)
    # Assert
    assert "USD 123 per month" in text


# -- the substance of the rewrite ---------------------------------------------


@pytest.mark.parametrize(
    ("lang", "welcome"),
    [
        (
            "ja",
            "AI エージェントその他の自動化された手段による本サービスの利用を歓迎します",
        ),
        ("en", "We welcome use of the Service through scripts, programs, AI agents"),
    ],
)
def test_terms_welcome_scripts_and_agents(lang: str, welcome: str) -> None:
    # Arrange
    document = "terms"
    # Act
    text = legal_v2.render_markdown_source(document, lang)
    # Assert
    assert welcome in text


@pytest.mark.parametrize(
    "banned", ["non-human means", "automated use of the system", "bot, script"]
)
def test_terms_drop_the_automation_ban(banned: str) -> None:
    # Arrange
    document = "terms"
    # Act
    text = legal_v2.render_markdown_source(document, "en")
    # Assert
    assert banned not in text


@pytest.mark.parametrize(
    ("lang", "words"),
    [("ja", ("故意", "重大な過失")), ("en", ("intentionally", "gross negligence"))],
)
def test_liability_never_excludes_intent_or_gross_negligence(lang, words) -> None:
    # Arrange
    text = legal_v2.render_markdown_source("terms", lang)
    # Act
    clause = _section(text, "limitation-of-liability")
    # Assert
    assert [word for word in words if word not in clause] == []


@pytest.mark.parametrize(
    ("lang", "country"), [("ja", "アメリカ合衆国"), ("en", "United States of America")]
)
def test_privacy_names_the_foreign_country(lang: str, country: str) -> None:
    # Arrange
    text = legal_v2.render_markdown_source("privacy", lang)
    # Act
    section = _section(text, "cross-border")
    # Assert
    assert country in section


@pytest.mark.parametrize("lang", legal_v2.LANGUAGES)
def test_privacy_names_the_processors(lang: str) -> None:
    # Arrange
    text = legal_v2.render_markdown_source("privacy", lang)
    # Act
    section = _section(text, "processors")
    # Assert
    assert [n for n in ("Stripe", "Cloudflare", "Umami") if n not in section] == []


@pytest.mark.parametrize("lang", legal_v2.LANGUAGES)
def test_privacy_has_every_appi_section(lang: str) -> None:
    # Arrange
    anchors = ("controller", "purposes", "processors", "cross-border", "security")
    anchors += ("retention", "requests", "contact")
    # Act
    text = legal_v2.render_markdown_source("privacy", lang)
    # Assert
    assert [a for a in anchors if "{#" + a + "}" not in text] == []
