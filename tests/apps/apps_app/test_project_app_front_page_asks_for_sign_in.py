"""Clew's page leads a visitor to sign-in, though its manifest has no mount policy.

It answered 200 with an empty workspace that said "Authentication required",
while every other app led to the sign-in page.
"""

import pytest
from django.contrib.auth import get_user_model

from apps.infra.project_app.models import Project

pytest.importorskip("scitex_clew")

pytestmark = pytest.mark.django_db

CLEW = "/apps/clew/"


def test_a_visitor_who_opens_clew_is_sent_to_sign_in(client):
    # Arrange
    sign_in = f"/auth/login/?next={CLEW}"
    # Act
    response = client.get(CLEW)
    # Assert
    assert (response.status_code, response["Location"]) == (302, sign_in)


def test_a_signed_in_user_opens_clew_with_a_project(client):
    # Arrange
    user = get_user_model().objects.create_user(
        username="clew-reader", email="clew-reader@example.com", password="x"
    )
    Project.objects.create(slug="study", name="study", owner=user)
    client.force_login(user)
    # Act
    response = client.get(CLEW, {"project": "clew-reader/study"})
    # Assert
    assert response.status_code == 200


def test_the_public_badge_of_clew_asks_for_no_sign_in(client):
    # Arrange
    badge = f"{CLEW}badge/{'0' * 64}/"
    # Act
    response = client.get(badge)
    # Assert
    assert response.status_code != 302
