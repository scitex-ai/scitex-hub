#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One plan story, from one place: settings.CLOUD_PLAN via plan_facts.

UX audit 2026-12-04 (M1, card hub-ux-pricing-story-inconsistent-20261204)
found five different plan stories across the site. Operator decision
2026-12-04 (card hub-ux-monthly-plan-model-20261204), revised for the beta
2026-12-15: a FREE plan plus two MONTHLY plans, Academic and General, with
the same terms (included usage credit, card required, first month free,
cancel anytime, overage metered up to a user-set cap); prices are the
pricing.json rows CLOUD_PLAN cites, and subscribing is "coming soon" while
card payment is off.

Every surface (landing, signup, pricing, Billing, Spend controls, both 特商法
pages and /api/me; Home for old copy only) is rendered through the real URLconf
and middleware and must (a) state the CLOUD_PLAN facts, (b) carry none of the
retired paid-plan copy ("Pro", the academic coupon) and (c) state no storage
figure other than the SSOT's. A second test changes CLOUD_PLAN, the catalogue
rows it cites (and the enforced quota and credit grant) and checks every page
follows, so no surface can be hard-coding a value.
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
    "terms": "/terms/",
}
SIGNED_IN = {
    "billing": "/accounts/settings/billing/",
    "spend": "/accounts/settings/spend/",
    "home": "/",
}
#: The pages that tell the whole two-plan story. Home states no plan facts since
#: it opens on the apps (operator 2026-12-18); it is still checked for old copy.
STORY = ("landing", "signup", "pricing", "billing", "spend", "tokushoho_en")

#: Retired paid-plan copy. ``\bPro\b`` is word-bounded so "Professional
#: services" does not trip it; the academic price is its own plan, never a
#: coupon or a "50% off" line.
BANNED = {
    # "SciTeX Cloud Pro ..." is the name of the monthly plans (operator
    # 2026-12-16), set in CLOUD_PLAN; a bare "Pro" is still the retired copy.
    "Pro": re.compile(r"(?<!Cloud )\bPro\b"),
    "academic coupon": re.compile(r"ACADEMIC50|50\s?% off", re.I),
    # Operator 2026-12-04 (uid 417): purchased credit is non-refundable (except
    # where the law requires) and never expires. No page may promise a refund
    # window or an expiry.
    "refund window": re.compile(r"refundable within \d+\s*days", re.I),
    "返金期間": re.compile(r"\d+\s*日以内[^。]{0,30}返金"),
    "credit expiry": re.compile(
        r"credit (?:expires|will expire)(?! when the service ends)|credit is valid (?:for|until)",
        re.I,
    ),
    "有効期限あり": re.compile(r"有効期限(?:は\s*\d|があります)"),
    # Decided copy only (uid 443): no open review markers on any page.
    "pending review": re.compile(r"pending operator review", re.I),
    # USD only, no yen estimate anywhere (uid 443); the card-issuer note
    # ("円換算額は…カード会社が定めるレート") names no amount and stays.
    "yen estimate": re.compile(
        r"¥\s?\d|\d[\d,.]*\s?円|円換算（参考）|Yen \(reference\)|≈\s?¥"
    ),
    # No hardship exceptions and no outage compensation (uids 426, 431).
    "hardship": re.compile(r"hardship|case[- ]by[- ]case", re.I),
    "outage compensation": re.compile(
        r"compensat|re-?credit(?:ed)?\b|refunded or re-credited|補填", re.I
    ),
}

#: A storage ALLOWANCE stated in prose ("16 GB of storage", "storage 16 GB",
#: "16 GB included", "ストレージ 16 GB"). Every number found must be an SSOT one.
STORAGE_FIGURE = re.compile(
    r"(\d+)\s*GB of storage|storage\s+(\d+)\s*GB|ストレージ\s*(\d+)\s*GB"
    r"|(\d+)\s*GB\s+(?:Cool\s+storage\s+)?included"
)


@pytest.fixture(autouse=True)
def _japanese_texts(compiled_catalogs):
    """The Japanese page reads the catalogue as the repository holds it."""


def _visible_text(html: str) -> str:
    html = re.sub(r"(?s)<!--.*?-->", " ", html)
    html = re.sub(r"(?s)<(script|style)\b[^>]*>.*?</\1>", " ", html)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def _free_verified_user(django_user_model, username):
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


def _render_all(django_user_model, username) -> dict:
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


def _story_values(facts, *, lang: str) -> tuple[str, ...]:
    """What a story page must say, in the page's language, from the facts."""
    with translation.override(lang):
        live = plan_facts()
        free, terms = live.free, live.paid_terms
        values = [
            free.name,
            f"{free.storage_gb} GB",
            f"${free.included_credit_usd:.2f}",
        ]
        for plan in live.paid:
            values += [plan.name, plan.price_text]
        if not terms.storage_tba:
            values.append(f"{terms.storage_gb} GB")
        if not terms.credit_tba:
            values.append(terms.credit_text)
    return tuple(values)


def _states_the_terms(text, facts, *, lang: str) -> bool:
    """The free first month and the cancelling, in one sentence or one by one."""
    terms = facts.paid_terms
    with translation.override(lang):
        tr = translation.gettext
        month = not terms.first_month_free or tr("First month free.") in text
        cancel = not terms.cancel_anytime or tr("Cancel anytime.") in text
        return (month and cancel) or tr(
            "When it starts: a card is needed, the first month is free, and you can "
            "cancel anytime."
        ) in text


def _check(pages, facts) -> tuple:
    api_me = pages.pop("api_me")
    missing = []
    for name in STORY:
        for value in _story_values(facts, lang="en"):
            if value not in pages[name]:
                missing.append((name, value))
    for value in _story_values(facts, lang="ja"):
        if value not in pages["tokushoho"]:
            missing.append(("tokushoho", value))
    missing += [
        (name, "terms")
        for name in (*STORY, "tokushoho")
        if not _states_the_terms(
            pages[name], facts, lang="ja" if name == "tokushoho" else "en"
        )
    ]
    coming_soon = [
        name
        for name in ("landing", "signup", "pricing", "billing", "spend", "tokushoho_en")
        if "coming soon" not in pages[name].lower()
    ] + ([] if "近日開始予定" in pages["tokushoho"] else ["tokushoho"])
    allowed = {str(facts.free.storage_gb)} | (
        set() if facts.paid_terms.storage_tba else {str(facts.paid_terms.storage_gb)}
    )
    stray_storage = sorted(
        {
            (name, number)
            for name, text in pages.items()
            for match in STORAGE_FIGURE.finditer(text)
            for number in match.groups()
            if number and number not in allowed
        }
    )
    banned = [
        (name, label, pattern.search(text).group(0))
        for name, text in pages.items()
        for label, pattern in BANNED.items()
        if pattern.search(text)
    ]
    api = (
        api_me["plan"],
        [p["id"] for p in api_me["plans"]],
        api_me["plans"][1]["price_usd_month"],
    )
    return missing, coming_soon, stray_storage, banned, api


@pytest.fixture
def plan_defaults(settings):
    settings.SUBSCRIPTIONS_ENABLED = False
    settings.CREDITS = {**settings.CREDITS, "purchases_enabled": False}
    return settings


@pytest.mark.django_db
def test_every_plan_surface_states_the_two_plans_and_no_retired_copy(
    plan_defaults, django_user_model
):
    # Arrange
    facts = plan_facts()
    # Act
    pages = _render_all(django_user_model, "plan-ssot")
    # Assert
    missing, coming_soon, stray, banned, api = _check(pages, facts)
    assert (missing, coming_soon, stray, banned, api) == (
        [],
        [],
        [],
        [],
        (facts.id, ["free", "academic", "general"], str(facts.paid[0].price_usd_month)),
    )


@pytest.fixture
def storage_quota_73gb():
    """The configured default storage quota, as SCITEX_HUB_QUOTA_STORAGE_TOTAL_GB=73
    would have set it at import (quotas.py reads the env once); restored after."""
    from config.settings import quotas

    before = quotas.STORAGE_QUOTAS["total_gb"]
    quotas.STORAGE_QUOTAS["total_gb"] = 73
    yield 73
    quotas.STORAGE_QUOTAS["total_gb"] = before


@pytest.fixture
def changed_catalogue(monkeypatch):
    """The paid rows as an operator edit of pricing.json would leave them."""
    import copy

    from apps.infra.public_app import pricing

    original = pricing.load_pricing

    def load():
        data = copy.deepcopy(original())
        for row in data["published_prices"]:
            if row["id"] not in ("subscription-student", "subscription-general"):
                continue
            row["amount"] = 7 if row["id"] == "subscription-student" else 11
            attrs = row["attributes"]
            attrs["included_storage"]["amount"] = 96
            attrs["included_compute_credit"]["amount"] = 12.5
            attrs["free_trial"]["days"] = 14
            attrs.pop("cancel_anytime", None)
        return data

    monkeypatch.setattr(pricing, "load_pricing", load)


@pytest.mark.django_db
def test_changing_cloud_plan_changes_every_rendered_surface(
    plan_defaults, django_user_model, storage_quota_73gb, changed_catalogue
):
    # Arrange
    free, academic, general = plan_defaults.CLOUD_PLAN["plans"]
    plan_defaults.CLOUD_PLAN = {
        **plan_defaults.CLOUD_PLAN,
        "plans": [
            {**free, "name": "SciTeX Cloud Plan-Z"},
            {**academic, "name": "SciTeX Cloud Plan-A"},
            {**general, "name": "SciTeX Cloud Plan-G"},
        ],
    }
    plan_defaults.CREDITS = {**plan_defaults.CREDITS, "free_monthly_grant_usd": "7.25"}
    facts = plan_facts()
    # Act
    pages = _render_all(django_user_model, "plan-ssot-changed")
    # Assert
    missing, coming_soon, stray, banned, api = _check(pages, facts)
    followed = [
        name
        for name in STORY
        if not all(
            v in pages[name]
            for v in (
                "SciTeX Cloud Plan-Z",
                "SciTeX Cloud Plan-A",
                "SciTeX Cloud Plan-G",
                "73 GB",
                "$7.25",
                "$7.00 per month",
                "$11.00 per month",
                "96 GB",
                "$12.50",
                "First 14 days free.",
            )
        )
        or re.search(r"cancel anytime|first month is free", pages[name], re.I)
    ]
    assert (followed, missing, stray, api[2]) == ([], [], [], "7")


def test_cloud_plan_is_a_free_plan_plus_two_catalogue_plans_with_payment_off(
    settings,
):
    # Arrange
    plans = {p["id"]: p for p in settings.CLOUD_PLAN["plans"]}
    # Act
    observed = (
        sorted(plans),
        plans["academic"]["catalog_id"],
        plans["general"]["catalog_id"],
        settings.SUBSCRIPTIONS_ENABLED,
        bool(settings.CREDITS.get("purchases_enabled")),
    )
    # Assert
    assert observed == (
        ["academic", "free", "general"],
        "subscription-student",
        "subscription-general",
        False,
        False,
    )


def test_the_free_plan_allowances_are_never_restated_in_cloud_plan(settings):
    """Free storage and credit come from their enforcers (quota, ledger)."""
    # Arrange
    free = next(p for p in settings.CLOUD_PLAN["plans"] if p["id"] == "free")
    # Act
    restated = {"storage_gb", "included_credit_usd"} & set(free)
    # Assert
    assert restated == set()


# ------------------------------------------------- credit packs + compile fee

#: Pages that state the prepaid credit packs and the PDF compile fee
#: (settings.CREDITS through plan_facts). Terms state the fee only.
PACK_PAGES = ("pricing", "billing", "tokushoho", "tokushoho_en")
FEE_PAGES = PACK_PAGES + ("terms",)


def _amount(text: str) -> re.Pattern:
    """``USD 3`` but not the start of ``USD 30``."""
    return re.compile(re.escape(text) + r"(?![\d.])")


def _pack_misses(pages, facts) -> list:
    misses = [
        (name, value)
        for name in PACK_PAGES
        for pack in facts.packs
        for value in (pack.price_text, pack.credit_text)
        if not _amount(value).search(pages[name])
    ]
    misses += [
        (name, facts.compile_fee_text)
        for name in FEE_PAGES
        if not _amount(facts.compile_fee_text).search(pages[name])
    ]
    return misses


def test_packs_are_charged_in_usd_from_the_one_settings_place(settings):
    # Arrange
    rows = settings.CREDITS["packs"]
    # Act
    observed = [(sorted(row), row["price_usd"], row["credit_usd"]) for row in rows]
    # Assert
    assert observed == [
        (["credit_usd", "id", "price_usd"], "3.00", "3.00"),
        (["credit_usd", "id", "price_usd"], "10.00", "10.00"),
        (["credit_usd", "id", "price_usd"], "30.00", "30.00"),
    ]


@pytest.mark.django_db
def test_terms_and_both_tokushoho_pages_say_account_deletion_forfeits_credit(
    plan_defaults, django_user_model
):
    # Arrange
    needles = {
        "terms": "Deleting your account forfeits unused Credit.",
        "tokushoho_en": "Deleting your account forfeits unused credit.",
        "tokushoho": "アカウントを削除した場合、未使用のクレジットは失効します。",
    }
    # Act
    pages = _render_all(django_user_model, "plan-forfeit")
    # Assert
    assert [name for name, text in needles.items() if text not in pages[name]] == []


@pytest.mark.django_db
def test_credit_packs_and_compile_fee_render_from_the_ssot(
    plan_defaults, django_user_model
):
    # Arrange
    facts = plan_facts()
    # Act
    pages = _render_all(django_user_model, "plan-packs")
    pages.pop("api_me")
    # Assert
    assert (_pack_misses(pages, facts), len(facts.packs) > 0) == ([], True)


@pytest.mark.django_db
def test_changing_the_packs_and_fee_changes_every_page_and_leaves_no_old_value(
    plan_defaults, django_user_model
):
    # Arrange
    old = plan_facts()
    plan_defaults.CREDITS = {
        **plan_defaults.CREDITS,
        "packs": [{"id": "pack-test", "credit_usd": "2.75", "price_usd": "2.50"}],
        "operation_fees_usd": {"writer.compiles.create": "0.25"},
    }
    new = plan_facts()
    stale = [_amount(text) for pack in old.packs for text in (pack.price_text,)]
    stale.append(_amount(old.compile_fee_text))
    # Act
    pages = _render_all(django_user_model, "plan-packs-changed")
    pages.pop("api_me")
    # Assert
    leftovers = sorted(
        (name, pattern.pattern)
        for name in FEE_PAGES
        for pattern in stale
        if pattern.search(pages[name])
    )
    assert (_pack_misses(pages, new), leftovers) == ([], [])


def test_the_compile_fee_is_not_in_the_free_public_tier(settings):
    # Arrange
    tier = settings.SCITEX_API_PUBLIC_TIER
    # Act
    observed = (
        "writer.compiles.create" in tier,
        settings.CREDITS["operation_fees_usd"].get("writer.compiles.create"),
    )
    # Assert
    assert observed == (False, "0.10")


# ------------------------------------------- credit at service end (uid 443)

SERVICE_END = {
    "terms": (
        "where reasonably possible",
        "without prior notice",
        "Unused Credit expires when the service ends and is not refunded.",
        "does not expire while the service is provided",
    ),
    "tokushoho_en": (
        "where reasonably possible",
        "without prior notice",
        "Unused credit expires when the service ends and is not refunded.",
        "does not expire while the service is provided",
    ),
    "tokushoho": (
        "合理的に可能な限り事前にお知らせします",
        "事前の通知なく本サービスを停止または終了することがあります",
        "本サービスが終了した場合、未使用のクレジットは失効し、返金はいたしません。",
        "本サービスの提供期間中は失効しません",
    ),
}


@pytest.mark.django_db
def test_terms_and_both_tokushoho_pages_state_the_service_end_rule(
    plan_defaults, django_user_model
):
    # Arrange
    expected = SERVICE_END
    # Act
    pages = _render_all(django_user_model, "plan-service-end")
    # Assert
    assert [
        (name, text)
        for name, texts in expected.items()
        for text in texts
        if text not in pages[name]
    ] == []


def test_no_template_carries_an_open_operator_review_marker():
    # Arrange
    from pathlib import Path

    root = Path(__file__).resolve().parents[3] / "apps" / "infra"
    marker = re.compile(r"pending[ _-]operator[ _-]review", re.I)
    # Act
    hits = [
        str(path.relative_to(root))
        for path in root.rglob("*.html")
        if marker.search(path.read_text(encoding="utf-8", errors="replace"))
    ]
    # Assert
    assert hits == []
