"""The monthly plans are named once, in settings.CLOUD_PLAN, and every surface reads it.

Operator 2026-12-16: "SciTeX Cloud Pro General" ($39/month) and "SciTeX Cloud
Pro Academic" ($19/month). The catalogue rows carry no name of their own;
pages, Stripe product names (hence receipts), the API and the translations
follow CLOUD_PLAN. No mocks: real Postgres, and a hand-rolled Stripe fake for
the bootstrap command (Stripe test mode is the one allowed stand-in).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse

from apps.infra.public_app.management.commands.stripe_bootstrap_test import (
    ensure_product,
)
from apps.infra.public_app.pricing import PRICING_PATH, load_pricing

ROOT = Path(__file__).resolve().parents[3]
NAMES = {
    "subscription-student": "SciTeX Cloud Pro Academic",
    "subscription-general": "SciTeX Cloud Pro General",
}
PRICES = {"subscription-student": 19, "subscription-general": 39}


def _rows():
    return {r["id"]: r for r in load_pricing()["published_prices"]}


def test_cloud_plan_names_the_two_monthly_plans(settings):
    # Arrange
    plans = settings.CLOUD_PLAN["plans"]
    # Act
    names = {p["catalog_id"]: p["name"] for p in plans if p.get("catalog_id")}
    # Assert
    assert names == NAMES


def test_the_catalogue_rows_carry_no_name_of_their_own():
    # Arrange
    raw = json.loads(PRICING_PATH.read_text(encoding="utf-8"))["published_prices"]
    # Act
    labelled = [r["id"] for r in raw if r["id"] in NAMES and "label" in r]
    # Assert
    assert labelled == []


def test_the_loaded_catalogue_is_labelled_from_cloud_plan():
    # Arrange
    rows = _rows()
    # Act
    labels = {rid: rows[rid]["label"] for rid in NAMES}
    # Assert
    assert labels == NAMES


def test_the_prices_stay_39_and_19_dollars_a_month():
    # Arrange
    rows = _rows()
    # Act
    prices = {rid: (rows[rid]["amount"], rows[rid]["unit"]) for rid in PRICES}
    # Assert
    assert prices == {rid: (amount, "month") for rid, amount in PRICES.items()}


def test_a_rename_in_cloud_plan_reaches_every_reader(settings):
    # Arrange
    plans = [dict(p) for p in settings.CLOUD_PLAN["plans"]]
    for p in plans:
        if p["id"] == "general":
            p["name"] = "Renamed General"
    settings.CLOUD_PLAN = {**settings.CLOUD_PLAN, "plans": plans}
    # Act
    label = _rows()["subscription-general"]["label"]
    # Assert
    assert label == "Renamed General"


@pytest.mark.django_db
def test_the_price_list_api_names_each_plan():
    # Arrange
    client = Client()
    # Act
    rows = client.get("/api/v1/hub/prices", {"limit": 200}).json()["data"]
    names = {r["id"]: r.get("name") for r in rows if r["kind"] == "plan"}
    # Assert
    assert (names["plan.academic"], names["plan.general"]) == (
        NAMES["subscription-student"],
        NAMES["subscription-general"],
    )


@pytest.mark.django_db
def test_the_pricing_page_prints_both_names(client):
    # Arrange
    url = reverse("public_app:pricing")
    # Act
    html = client.get(url).content.decode()
    # Assert
    assert all(name in html for name in NAMES.values())


# ------------------------------------------------------------ Stripe labels
class _Product:
    def __init__(self, id, name):
        self.id = id
        self.name = name


class _Products:
    def __init__(self, existing):
        self.existing = existing
        self.modified = []
        self.created = []

    def list(self, ids, limit):
        return type("L", (), {"data": [p for p in self.existing if p.id in ids]})()

    def modify(self, product_id, **fields):
        self.modified.append((product_id, fields))
        return fields

    def create(self, **fields):
        self.created.append(fields)
        return _Product(fields["id"], fields["name"])


class FakeStripeClient:
    def __init__(self, existing=()):
        self.Product = _Products(list(existing))


def test_bootstrap_renames_an_existing_stripe_product():
    # Arrange
    row = _rows()["subscription-general"]
    stripe_client = FakeStripeClient(
        [_Product("scitex-subscription-general", "SciTeX Cloud General")]
    )
    # Act
    ensure_product(stripe_client, row)
    # Assert
    assert stripe_client.Product.modified == [
        ("scitex-subscription-general", {"name": NAMES["subscription-general"]})
    ]


def test_bootstrap_leaves_a_correctly_named_product_alone():
    # Arrange
    row = _rows()["subscription-student"]
    stripe_client = FakeStripeClient(
        [_Product("scitex-subscription-student", NAMES["subscription-student"])]
    )
    # Act
    ensure_product(stripe_client, row)
    # Assert
    assert stripe_client.Product.modified == []


# ------------------------------------------------------- no hard-coded names
_OLD_LABEL = re.compile(
    r"(Cloud (Academic|General|Standard)\b|Academic (or|and) General|Academic / General)"
)


def test_no_template_hard_codes_a_plan_label():
    # Arrange
    templates = [p for p in (ROOT / "apps").rglob("*.html")]
    # Act
    offenders = [
        str(p.relative_to(ROOT))
        for p in templates
        if _OLD_LABEL.search(
            re.sub(
                r"\{% comment %\}.*?\{% endcomment %\}",
                "",
                p.read_text(encoding="utf-8"),
                flags=re.S,
            )
        )
    ]
    # Assert
    assert offenders == []


def test_the_japanese_catalogue_translates_the_new_names():
    # Arrange
    po = (ROOT / "locale" / "ja" / "LC_MESSAGES" / "django.po").read_text(
        encoding="utf-8"
    )
    # Act
    missing = [
        n
        for n in NAMES.values()
        if f'msgid "{n}"\nmsgstr "' not in po or f'msgid "{n}"\nmsgstr ""' in po
    ]
    # Assert
    assert missing == []
