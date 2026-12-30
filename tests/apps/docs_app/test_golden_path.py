#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The Golden path docs page: ten steps in order, prices only from the SSOT."""

import re
from pathlib import Path

import pytest
from django.test import Client

from apps.infra.public_app.plan_facts import plan_facts
from apps.workspace.docs_app.views import DOCS_PAGES

PROJECT_ROOT = Path(__file__).resolve().parents[3]
TEMPLATE = (
    PROJECT_ROOT
    / "apps"
    / "workspace"
    / "docs_app"
    / "templates"
    / "docs_app"
    / "docs_golden_path.html"
)
URL = "/apps/docs/content/golden-path/"
STEPS = [
    "signup",
    "verify-email",
    "first-project",
    "write-compile",
    "figure",
    "clew-claim",
    "live-paper",
    "share",
    "api-key",
    "first-api-call",
]
#: Same shape the pricing SSOT test refuses: a currency sign before a number.
PRICE_LITERAL = re.compile(r"(?:[$¥]\s?\d[\d,]*)|(?:\d[\d,]*\s?円)")


def test_golden_path_follows_overview_in_page_order():
    # Arrange
    slugs = [p["slug"] for p in DOCS_PAGES]
    # Act
    first_two = slugs[:2]
    # Assert
    assert first_two == ["overview", "golden-path"]


def test_golden_path_is_in_getting_started_section():
    # Arrange
    pages = {p["slug"]: p for p in DOCS_PAGES}
    # Act
    section = pages["golden-path"]["section"]
    # Assert
    assert section == "getting-started"


@pytest.mark.django_db
def test_golden_path_page_returns_200():
    # Arrange
    client = Client()
    # Act
    response = client.get(URL)
    # Assert
    assert response.status_code == 200


@pytest.mark.django_db
def test_golden_path_lists_ten_steps_in_order():
    # Arrange
    client = Client()
    # Act
    html = client.get(URL).content.decode()
    # Assert
    assert re.findall(r'data-golden-step="([a-z-]+)"', html) == STEPS


def test_golden_path_template_has_no_price_literal():
    # Arrange
    source = TEMPLATE.read_text(encoding="utf-8")
    # Act
    found = PRICE_LITERAL.findall(source)
    # Assert
    assert found == []


@pytest.mark.django_db
def test_golden_path_shows_free_credit_from_plan_facts():
    # Arrange
    expected = plan_facts().free.credit_text
    # Act
    html = Client().get(URL).content.decode()
    # Assert
    assert expected in html


@pytest.mark.django_db
def test_golden_path_shows_compile_fee_from_plan_facts():
    # Arrange
    expected = plan_facts().compile_fee_text
    # Act
    html = Client().get(URL).content.decode()
    # Assert
    assert expected in html
