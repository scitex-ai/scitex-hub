"""The public pages claim nothing that a visitor cannot see or check."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client

from apps.infra.project_app.models import Project
from apps.infra.public_app.models import Publication

pytestmark = pytest.mark.django_db
EXAMPLE = (
    Path(__file__).resolve().parents[3] / "apps/infra/project_app/showcase_payload"
)


def _page(path: str, language="en") -> str:
    client = Client(HTTP_ACCEPT_LANGUAGE=language)
    client.cookies["django_language"] = language
    return client.get(path).content.decode()


@pytest.mark.parametrize(
    "language, words",
    [
        ("en", "Red is on purpose"),
        ("ja", "赤は意図したものです"),
    ],
)
def test_the_provenance_picture_says_why_it_is_red(language, words):
    # Arrange
    path = "/landing/"
    # Act
    page = _page(path, language)
    # Assert
    assert words in page


@pytest.mark.parametrize("address", ["/docs/", "/docs/web-api/"])
def test_the_menu_of_the_first_page_leads_to_the_documents(address):
    # Arrange
    page = _page("/landing/")
    # Act
    menu = page.split("data-stx-section-nav", 1)[1].split("</nav>")[0]
    # Assert
    assert f'href="{address}"' in menu


@pytest.mark.parametrize("address", ["app.slack.com", "/publications/"])
def test_the_footer_leads_nowhere_empty(address):
    # Arrange
    page = _page("/about/")
    # Act
    footer = page.split('id="site-footer"', 1)[1].split("</footer>")[0]
    # Assert
    assert address not in footer


def test_no_publication_is_one_plain_sentence():
    # Arrange
    path = "/publications/"
    # Act
    page = _page(path)
    # Assert
    assert "We know of no publication made with SciTeX yet." in page


@pytest.mark.parametrize("number", ["3+", "Institutions", "Countries", "stat-value"])
def test_publications_come_without_numbers_nobody_can_check(number):
    # Arrange
    Publication.objects.create(title="A paper", authors="A", journal="J", year=2026)
    # Act
    page = _page("/publications/")
    # Assert
    assert number not in page


def test_about_does_not_say_that_results_are_reproduced():
    # Arrange
    path = "/about/"
    # Act
    page = _page(path)
    # Assert
    assert "Maintains a state of" not in page


def test_the_demo_shows_the_hash_of_its_data(settings):
    # Arrange
    cache.clear()
    owner = User.objects.create_user("fv-demo")
    Project.objects.bulk_create(
        [
            Project(
                name="example",
                slug="example",
                owner=owner,
                visibility="public",
                local_path=str(EXAMPLE),
            )
        ]
    )
    settings.SCITEX_HUB_SHOWCASE_PROJECT = "fv-demo/example"
    expected = hashlib.sha256((EXAMPLE / "data/sample.csv").read_bytes()).hexdigest()
    # Act
    page = _page("/demo/")
    # Assert
    assert re.findall(r'data-recorded-hash="(\w+)"', page) == [expected]
