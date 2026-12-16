#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The beta pricing decision, held in the price catalogue and the plan facts.

Operator decision for the beta (card beta1215-paid-credits-missing):

* Free: no card; the enforced storage quota; the monthly free compute credit;
  the API can be tried without a key, limited per IP address per hour; all
  free usage shares one global monthly budget, and when it is spent free
  compute pauses until next month while viewing and storage keep working.
* Two monthly plans, Academic (university or research email) and General,
  with the same terms: card required, first month free, cancel anytime,
  storage and compute credit included, overage metered up to a cap the user
  sets.
* Prepaid credit packs; purchased credit never expires and is not refundable
  except where the law requires.
* The monthly plans are shown as "coming soon" until subscriptions are live
  (settings.SUBSCRIPTIONS_ENABLED), never by copy.

These tests read every number from the catalogue or the settings, so they pin
the STRUCTURE of the decision (two paid rows with shared terms, the fields
exist, the pages render them) rather than restating a price.
"""

from __future__ import annotations

import re
from decimal import Decimal

import pytest
from django.test import Client

from apps.infra.public_app.plan_facts import plan_facts
from apps.infra.public_app.pricing import load_pricing

PAID_ROWS = ("subscription-student", "subscription-general")


def _rows():
    return {r["id"]: r for r in load_pricing()["published_prices"]}


def _visible_text(html: str) -> str:
    html = re.sub(r"(?s)<!--.*?-->", " ", html)
    html = re.sub(r"(?s)<(script|style)\b[^>]*>.*?</\1>", " ", html)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def _shared_terms(row):
    attrs = row["attributes"]
    return {
        "unit": row["unit"],
        "card_required": attrs.get("card_required"),
        "trial_days": attrs["free_trial"]["days"],
        "cancel_anytime": attrs.get("cancel_anytime"),
        "storage": attrs["included_storage"],
        "credit": attrs["included_compute_credit"],
        "overage": attrs["overage"],
        "cap": {k: v for k, v in attrs["spend_cap"].items() if k.endswith("_usd")},
    }


# ------------------------------------------------------------------ catalogue


def test_the_cloud_tier_is_the_free_plan_plus_academic_and_general():
    # Arrange
    data = load_pricing()
    cloud = next(t for t in data["tiers"] if t["id"] == "cloud")
    # Act
    observed = cloud["rows"]
    # Assert
    assert observed == ["subscription-free", *PAID_ROWS]


def test_academic_and_general_share_every_term_but_price():
    # Arrange
    rows = _rows()
    # Act
    terms = [_shared_terms(rows[rid]) for rid in PAID_ROWS]
    # Assert
    assert terms[0] == terms[1]


def test_the_paid_terms_state_card_trial_cap_and_live_credit():
    # Arrange
    terms = _shared_terms(_rows()["subscription-general"])
    # Act
    observed = (
        terms["unit"],
        terms["card_required"],
        terms["trial_days"],
        terms["cancel_anytime"],
        terms["credit"].get("coming_soon"),
        terms["overage"],
        sorted(terms["cap"]),
    )
    # Assert
    assert observed == (
        "month",
        True,
        30,
        True,
        None,
        "metered",
        ["default_usd", "max_usd"],
    )


def test_only_the_academic_plan_has_an_eligibility_rule_and_costs_less():
    # Arrange
    rows = _rows()
    academic, general = (rows[rid] for rid in PAID_ROWS)
    # Act
    observed = (
        bool(academic["attributes"].get("eligibility")),
        bool(general["attributes"].get("eligibility")),
        0 < academic["amount"] < general["amount"],
    )
    # Assert
    assert observed == (True, False, True)


def test_the_free_row_needs_no_card():
    # Arrange
    attrs = _rows()["subscription-free"]["attributes"]
    # Act
    observed = attrs.get("no_card_required")
    # Assert
    assert observed is True


def test_the_catalogue_carries_no_second_copy_of_the_keyless_limit():
    """The keyless allowance is the rate limiter's own setting, read by the
    pages; a number in the catalogue would be a second source."""
    # Arrange
    rows = _rows()
    # Act
    copies = [rid for rid, r in rows.items() if "anonymous_api" in r.get("attributes", {})]
    # Assert
    assert copies == []


@pytest.mark.parametrize("plan", PAID_ROWS)
def test_each_paid_plan_caps_overage_at_10_default_and_200_max(plan):
    # Arrange
    cap = _rows()[plan]["attributes"]["spend_cap"]
    # Act
    observed = (cap["default_usd"], cap["max_usd"])
    # Assert
    assert observed == (10, 200)


@pytest.mark.parametrize("plan", PAID_ROWS)
def test_the_free_first_month_carries_no_reduced_trial_credit(plan):
    """First month free = the whole plan, so its included credit applies."""
    # Arrange
    attrs = _rows()[plan]["attributes"]
    # Act
    observed = (attrs["free_trial"], attrs["included_compute_credit"]["amount"])
    # Assert
    assert observed == ({"days": 30}, 10)


# ----------------------------------------------------------------- plan facts


def test_plan_facts_read_the_paid_plans_from_the_catalogue(settings):
    # Arrange
    settings.SUBSCRIPTIONS_ENABLED = False
    rows = _rows()
    expected = []
    for rid in PAID_ROWS:
        attrs = rows[rid]["attributes"]
        expected.append(
            (
                Decimal(str(rows[rid]["amount"])),
                attrs["included_storage"]["amount"],
                Decimal(str(attrs["included_compute_credit"]["amount"])),
                30,
                True,
                Decimal(str(attrs["spend_cap"]["default_usd"])),
                Decimal(str(attrs["spend_cap"]["max_usd"])),
                True,
            )
        )
    # Act
    observed = [
        (
            p.price_usd_month,
            p.storage_gb,
            p.included_credit_usd,
            p.trial_days,
            p.card_required,
            p.spend_cap_default_usd,
            p.spend_cap_max_usd,
            p.coming_soon,
        )
        for p in plan_facts().paid
    ]
    # Assert
    assert observed == expected


def test_the_paid_plans_are_live_only_when_subscriptions_are(settings):
    # Arrange
    settings.SUBSCRIPTIONS_ENABLED = True
    settings.STRIPE_SECRET_KEY = "sk_test_pricing-tests"  # plans open only on a test key
    # Act
    observed = [p.coming_soon for p in plan_facts().paid]
    # Assert
    assert observed == [False, False]


def test_plan_facts_state_the_free_limits_from_their_sources(settings):
    # Arrange
    settings.CREDITS = {**settings.CREDITS, "free_usage_cap_usd": "40"}
    settings.SCITEX_API_RATE_BUCKETS = {
        **settings.SCITEX_API_RATE_BUCKETS,
        "public": {"per_minute": None, "per_hour": 60, "per_day": None},
    }
    # Act
    facts = plan_facts()
    # Assert
    assert (
        facts.free.card_required,
        facts.free_usage_cap_usd,
        [(limit.calls, limit.window) for limit in facts.anonymous_api_limits],
    ) == (False, Decimal("40"), [(60, "per_hour")])


# ---------------------------------------------------------------- rendered


@pytest.fixture
def payments_off(settings):
    settings.SUBSCRIPTIONS_ENABLED = False
    settings.CREDITS = {**settings.CREDITS, "purchases_enabled": False}
    return settings


@pytest.mark.django_db
def test_pricing_page_has_a_credits_faq_from_the_ssot(payments_off):
    # Arrange
    facts = plan_facts()
    needles = (
        'data-credits-faq="',
        "Does purchased credit expire?",
        "Can I get a refund?",
        "What happens when my credit runs out?",
        "Do I need a card?",
        *(p.price_text for p in facts.paid),
    )
    # Act
    html = Client().get("/pricing/").content.decode()
    text = html + _visible_text(html)
    # Assert
    assert [n for n in needles if n not in text] == []


@pytest.mark.django_db
def test_pricing_page_states_the_free_limits_and_the_paid_terms(payments_off):
    # Arrange: the operator's keyless allowance, as the rate limiter holds it.
    payments_off.SCITEX_API_RATE_BUCKETS = {
        **payments_off.SCITEX_API_RATE_BUCKETS,
        "public": {"per_minute": None, "per_hour": 60, "per_day": None},
    }
    facts = plan_facts()
    terms = facts.paid_terms
    needles = (
        "60 calls per hour",
        f"${facts.free_usage_cap_usd:.2f}",
        f"{terms.storage_gb} GB",
        f"${terms.spend_cap_default_usd:.2f}",
        f"${terms.spend_cap_max_usd:.2f}",
    )
    # Act
    text = _visible_text(Client().get("/pricing/").content.decode())
    # Assert
    assert [n for n in needles if n not in text] == []


@pytest.mark.django_db
def test_pricing_page_marks_each_paid_plan_coming_soon(payments_off):
    # Arrange
    names = [p.name for p in plan_facts().paid]
    # Act
    text = _visible_text(Client().get("/pricing/").content.decode())
    # Assert
    assert [
        n
        for n in names
        if not re.search(re.escape(n) + r"[^<>]{0,160}?Coming soon", text, re.I)
    ] == []


@pytest.mark.django_db
def test_landing_compares_free_and_both_paid_plans(payments_off):
    # Arrange
    facts = plan_facts()
    # Act
    html = Client().get("/landing/").content.decode()
    text = _visible_text(html[html.index('id="pricing"') :])
    # Assert
    assert (
        [p.price_text for p in facts.paid if p.price_text not in text],
        "Coming soon" in text,
        re.findall(r"(?<!Cloud )\bPro\b|COUPON|50% off", text),
    ) == ([], True, [])


@pytest.mark.django_db
def test_legal_notices_never_call_compute_credit_coming_soon(payments_off):
    # Arrange
    client = Client()
    # Act
    en = _visible_text(client.get("/tokushoho-en/").content.decode())
    ja = _visible_text(client.get("/tokushoho/").content.decode())
    # Assert
    assert (
        re.findall(r"Compute credit[^.]{0,80}coming soon", en, re.I),
        re.findall(r"計算クレジット[^。]{0,40}近日", ja),
        "does not expire" in en,
    ) == ([], [], True)


# ------------------------------------------------- billing / spend formatting

_SETTINGS_TEMPLATES = (
    "apps/infra/spend_app/templates/spend_app/credits_billing.html",
    "apps/infra/spend_app/templates/spend_app/spend_settings.html",
)


def _template_source(rel: str) -> str:
    from pathlib import Path

    return (Path(__file__).resolve().parents[3] / rel).read_text(encoding="utf-8")


def test_billing_and_spend_render_dollars_through_the_usd_filter():
    """No 4- or 6-decimal dollar amounts ("$1.0000") on Billing or Spend."""
    # Arrange
    # Visible amounts only: a data-* attribute (``="{{ x|floatformat:4 }}"``)
    # is machine-read and keeps its precision.
    pattern = re.compile(r'(?<!=")\$?\{\{[^}]*floatformat:[3-9]')
    # Act
    found = [(rel, m.group(0)) for rel in _SETTINGS_TEMPLATES for m in pattern.finditer(_template_source(rel))]
    # Assert
    assert found == []


def test_estimate_badges_are_separated_from_the_text_before_them():
    """"Sessionsestimate" / "Your filesestimate": the badge glued to the label."""
    # Arrange
    glued = re.compile(r'\}\}(?:\{%[^%]*%\})?<span class="spend-badge"')
    # Act
    found = [rel for rel in _SETTINGS_TEMPLATES if glued.search(_template_source(rel))]
    # Assert
    assert found == []


def test_usd_filter_rounds_to_cents_and_flags_sub_cent_amounts():
    # Arrange
    from apps.infra.public_app.templatetags.plan_facts import usd

    # Act
    observed = [usd(v) for v in (Decimal("1"), Decimal("0.004"), Decimal("0"), Decimal("-0.5"), None)]
    # Assert
    assert observed == ["$1.00", "<$0.01", "$0.00", "−$0.50", ""]


def _verified_user(django_user_model, username):
    from apps.infra.auth_app.models import EmailVerification
    from apps.infra.auth_app.onboarding import begin_social_signup, mark_activated

    user = django_user_model.objects.create_user(
        username=username,
        password="x-plan-1",  # pragma: allowlist secret
        email=f"{username}@example.com",
    )
    EmailVerification.objects.create(user=user, email=user.email, is_verified=True)
    begin_social_signup(user, "email")
    mark_activated(user, pricing_id="subscription-free")
    return user


@pytest.mark.django_db
def test_billing_has_the_credits_faq(payments_off, django_user_model):
    # Arrange
    client = Client()
    client.force_login(_verified_user(django_user_model, "beta-billing-faq"))
    # Act
    html = client.get("/accounts/settings/billing/", follow=True).content.decode()
    # Assert
    assert 'data-credits-faq="' in html


@pytest.mark.django_db
def test_legal_notices_never_bill_the_free_first_month_retroactively(settings):
    # Arrange: the subscription wording renders once subscriptions are sold.
    settings.SUBSCRIPTIONS_ENABLED = True
    settings.STRIPE_SECRET_KEY = "sk_test_pricing-tests"  # plans open only on a test key
    client = Client()
    # Act
    en = _visible_text(client.get("/tokushoho-en/").content.decode())
    ja = _visible_text(client.get("/tokushoho/").content.decode())
    # Assert
    assert (
        re.findall(r"retroactive", en, re.I),
        re.findall(r"遡って", ja),
        "The first 30 days are free" in en,
    ) == ([], [], True)
