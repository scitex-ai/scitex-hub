#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One plan story, from one place: settings.CLOUD_PLAN via plan_facts.

UX audit 2026-12-04 (M1, card hub-ux-pricing-story-inconsistent-20261204):
landing, signup, pricing, Billing, Spend controls and the home welcome told
five different stories (free account / 30-day card trial / $19-$39 a month /
"add a card to start the trial" / 2 GB vs 32 GB). Operator decision: one free
plan plus prepaid credits, no subscriptions, card payment not live yet.

Every surface (plus the 特商法 pages and /api/me) is rendered through the
real URLconf and middleware and must (a) state the SSOT values and (b) carry
none of the retired trial/subscription copy. A second test changes the SSOT
and checks the pages follow, so no surface can be hard-coding the values.
"""

from __future__ import annotations

import re

import pytest
from django.test import Client
from django.utils import translation

from apps.infra.public_app.plan_facts import plan_facts

PUBLIC = {
    "landing": "/landing/",
    "signup": "/auth/signup/",
    "pricing": "/pricing/",
    "tokushoho": "/tokushoho/",
    "tokushoho_en": "/tokushoho-en/",
}
SIGNED_IN = {
    "billing": "/accounts/settings/billing/",
    "spend": "/accounts/settings/spend/",
    "home": "/",
}

#: Retired copy. ``\bPro\b`` and ``\btrial\b`` are word-bounded so
#: "Professional services" or "pro-rata" do not trip them.
BANNED = {
    "30-day": re.compile(r"30-day", re.I),
    "trial": re.compile(r"\btrial\b", re.I),
    "トライアル": re.compile(r"トライアル"),
    "card required": re.compile(r"card required", re.I),
    "Pro": re.compile(r"\bPro\b"),
}


def _paid_plan_prices() -> dict:
    """Every paid Cloud plan's "/mo" price, from the catalogue itself.

    A monthly PLAN price ("$19/mo") must not appear anywhere; a service floor
    price ("from $650/mo", the Self-Hosted maintenance contract) is a
    different product and stays, so the check is per plan price, not "/mo".
    """
    from apps.infra.public_app.pricing import format_amount, load_pricing

    return {
        f"/mo plan price {row['id']}": re.compile(
            re.escape(format_amount(row["amount"], row.get("unit", "month")))
        )
        for row in load_pricing()["published_prices"]
        if row.get("category") == "subscription" and (row.get("amount") or 0) > 0
    }


@pytest.fixture(scope="module", autouse=True)
def compiled_catalogs():
    """Compile locale/**/*.po -> .mo so the Japanese 特商法 page reads a real catalog."""
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    result = subprocess.run(
        [sys.executable, str(root / "scripts" / "i18n" / "compile_catalogs.py")],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    translation.trans_real._translations.clear()
    yield


def _visible_text(html: str) -> str:
    html = re.sub(r"(?s)<!--.*?-->", " ", html)
    html = re.sub(r"(?s)<(script|style)\b[^>]*>.*?</\1>", " ", html)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def _free_verified_user(django_user_model, username):
    from apps.infra.auth_app.models import EmailVerification
    from apps.infra.auth_app.onboarding import begin_social_signup, mark_activated

    user = django_user_model.objects.create_user(
        username=username, password="x-plan-1", email=f"{username}@example.com"
    )
    EmailVerification.objects.create(user=user, email=user.email, is_verified=True)
    begin_social_signup(user, "email")
    mark_activated(user, pricing_id="subscription-free")
    return user


def _render_all(django_user_model, username) -> dict[str, str]:
    pages = {}
    client = Client()
    for name, url in PUBLIC.items():
        response = client.get(url, follow=True)
        assert response.status_code == 200, (name, response.status_code)
        pages[name] = _visible_text(response.content.decode())
    client.force_login(_free_verified_user(django_user_model, username))
    for name, url in SIGNED_IN.items():
        response = client.get(url, follow=True)
        assert response.status_code == 200, (name, response.status_code)
        pages[name] = _visible_text(response.content.decode())
    pages["api_me"] = client.get("/api/me/").json()
    return pages


@pytest.fixture
def plan_defaults(settings):
    settings.SUBSCRIPTIONS_ENABLED = False
    settings.CREDITS = {**settings.CREDITS, "purchases_enabled": False}
    return settings


@pytest.mark.django_db
def test_every_plan_surface_states_the_ssot_and_no_retired_copy(
    plan_defaults, django_user_model
):
    # Arrange
    facts = plan_facts()
    storage = f"{facts.storage_gb} GB"
    credit = f"${facts.compute_credit_usd:.2f}"
    # /tokushoho/ is the Japanese legal page: the plan name renders in Japanese.
    with translation.override("ja"):
        ja_name = plan_facts().name
    # Act
    pages = _render_all(django_user_model, "plan-ssot")
    # Assert
    api_me = pages.pop("api_me")
    missing = [
        (name, value)
        for name, text in pages.items()
        for value in (
            (storage,)
            if name == "home"
            else (ja_name if name == "tokushoho" else facts.name, storage, credit)
        )
        if value not in text
    ]
    banned = [
        (name, label, pattern.search(text).group(0))
        for name, text in pages.items()
        for label, pattern in {**BANNED, **_paid_plan_prices()}.items()
        if pattern.search(text)
    ]
    coming_soon = [
        name
        for name in ("landing", "signup", "pricing", "billing", "spend")
        if "coming soon" not in pages[name].lower()
    ]
    assert (missing, banned, coming_soon, api_me["plan"]) == ([], [], [], facts.id)


@pytest.fixture
def storage_quota_73gb():
    """The configured default storage quota, as SCITEX_HUB_QUOTA_STORAGE_TOTAL_GB=73
    would have set it at import (quotas.py reads the env once); restored after."""
    from config.settings import quotas

    before = quotas.STORAGE_QUOTAS["total_gb"]
    quotas.STORAGE_QUOTAS["total_gb"] = 73
    yield 73
    quotas.STORAGE_QUOTAS["total_gb"] = before


@pytest.mark.django_db
def test_changing_the_ssot_changes_every_rendered_surface(
    plan_defaults, django_user_model, storage_quota_73gb
):
    # Arrange
    plan_defaults.CLOUD_PLAN = {
        **plan_defaults.CLOUD_PLAN,
        "id": "free-test",
        "name": "SciTeX Cloud Plan-Z",
    }
    plan_defaults.CREDITS = {
        **plan_defaults.CREDITS,
        "free_monthly_grant_usd": "7.25",
    }
    # Act
    pages = _render_all(django_user_model, "plan-ssot-changed")
    # Assert
    api_me = pages.pop("api_me")
    missing = [
        (name, value)
        for name, text in pages.items()
        for value in (
            ("73 GB",)
            if name == "home"
            else ("SciTeX Cloud Plan-Z", "73 GB") + ("$7.25",)
        )
        if value not in text
    ]
    assert (missing, api_me["plan"]) == ([], "free-test")


def test_cloud_plan_setting_is_the_one_free_prepaid_plan_with_payment_off(settings):
    # Arrange
    plan = settings.CLOUD_PLAN
    # Act
    observed = (
        plan["credit_model"],
        settings.SUBSCRIPTIONS_ENABLED,
        bool(settings.CREDITS.get("purchases_enabled")),
    )
    # Assert
    assert observed == ("prepaid", False, False)
