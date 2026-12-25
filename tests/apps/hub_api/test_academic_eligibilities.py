"""GET /api/v1/hub/academic-eligibilities/{id} over real HTTP: public, read-only, rate limited."""

from __future__ import annotations

import pytest
from django.test import Client

from apps.infra.spend_app.credits.meter import UNBOOKED_OPERATIONS

API = "/api/v1/hub/academic-eligibilities/"

pytestmark = pytest.mark.django_db


def _get(ident):
    return Client().get(API + ident)


def test_an_anonymous_caller_reads_an_answer_without_a_key():
    # Arrange
    ident = "u-tokyo.ac.jp"
    # Act
    response = _get(ident)
    # Assert
    assert (response.status_code, response.json()["data"]["status"]) == (200, "eligible")


@pytest.mark.parametrize(
    ("ident", "status"),
    [
        ("ox.ac.uk", "eligible"),
        ("gmail.com", "not_eligible"),
        ("example.com", "unknown"),
    ],
)
def test_the_three_answers(ident, status):
    # Arrange
    expected = status
    # Act
    body = _get(ident).json()["data"]
    # Assert
    assert body["status"] == expected


def test_an_address_is_reduced_to_its_domain():
    # Arrange
    ident = "someone@cs.stanford.edu"
    # Act
    body = _get(ident).json()["data"]
    # Assert
    assert (body["id"], body["domain"]) == ("cs.stanford.edu", "cs.stanford.edu")


def test_the_answer_names_the_plan_from_cloud_plan(settings):
    # Arrange
    entry = next(p for p in settings.CLOUD_PLAN["plans"] if p["id"] == "academic")
    # Act
    plan = _get("ox.ac.uk").json()["data"]["plan"]
    # Assert
    assert plan == {
        "id": "academic",
        "name": entry["name"],
        "pricing_id": entry["catalog_id"],
    }


def test_only_an_unknown_answer_links_the_manual_review():
    # Arrange
    idents = ("example.com", "ox.ac.uk")
    # Act
    links = [_get(i).json()["data"]["review_url"] for i in idents]
    # Assert
    assert (links[0].endswith("#academic-eligibility"), links[1]) == (True, None)


def test_a_keyless_call_carries_the_rate_limit_headers():
    # Arrange
    ident = "ox.ac.uk"
    # Act
    response = _get(ident)
    # Assert
    assert any(
        h.lower().startswith("ratelimit") or h.lower().startswith("x-ratelimit")
        for h in response.headers
    )


def test_reading_it_is_never_booked_as_usage():
    # Arrange
    operation = "hub.academic-eligibilities.get"
    # Act
    unbooked = operation in UNBOOKED_OPERATIONS
    # Assert
    assert unbooked


def test_writing_is_not_offered():
    # Arrange
    client = Client()
    # Act
    response = client.post(API + "ox.ac.uk")
    # Assert
    assert response.status_code == 405
