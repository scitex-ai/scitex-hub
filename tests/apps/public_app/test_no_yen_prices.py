"""Prices are always USD; no yen price is written anywhere on the plan pages
(operator 2026-12-05). The legacy BILLING_PLANS list rendered
``¥{{ plan.price_tax_included }}`` on Pricing and both 特商法 pages; it is gone.

Two checks: the template SOURCE (a yen sign before a number or a template
variable, or a yen amount), and the RENDERED pages with subscriptions on and
plans configured, so a hidden branch cannot bring it back.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse

from tests.mfa_session import force_login_with_mfa

TEMPLATES = Path(__file__).resolve().parents[3] / "apps" / "infra" / "public_app"
PAGES = (
    "templates/public_app/pages/pricing.html",
    "templates/public_app/legal/tokushoho.html",
    "templates/public_app/legal/tokushoho_en.html",
)
#: A yen sign before a number or a template variable, or a yen amount.
YEN_SOURCE = re.compile(r"¥\s*(?:\d|\{\{)|\d[\d,]*\s*円|\{\{[^}]*\}\}\s*円")
YEN_RENDERED = re.compile(r"¥\s*\d|\d[\d,]*\s*円")

PLANS = [
    {
        "name": "Pro (Test)",
        "price_tax_included": 1100,
        "interval": "month",
        "stripe_price_id": "price_test_pro_monthly",
    }
]


def test_no_plan_page_template_writes_a_yen_price():
    # Arrange
    sources = {name: (TEMPLATES / name).read_text(encoding="utf-8") for name in PAGES}
    # Act
    hits = [
        (name, match.group(0))
        for name, text in sources.items()
        for match in YEN_SOURCE.finditer(text)
    ]
    # Assert
    assert hits == []


@pytest.mark.django_db
def test_rendered_plan_pages_show_no_yen_price_even_with_subscriptions_on(
    settings, django_user_model
):
    # Arrange
    settings.SUBSCRIPTIONS_ENABLED = True
    settings.BILLING_PLANS = PLANS
    staff = django_user_model.objects.create_user(
        username="yen-staff",
        password="x-yen-1",
        is_staff=True,  # pragma: allowlist secret
    )
    client = Client()
    force_login_with_mfa(client, staff)
    names = ("public_app:pricing", "public_app:tokushoho", "public_app:tokushoho_en")
    # Act
    pages = {name: client.get(reverse(name)).content.decode("utf-8") for name in names}
    # Assert
    assert [
        (name, match.group(0))
        for name, html in pages.items()
        for match in YEN_RENDERED.finditer(html)
    ] == []
