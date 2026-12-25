"""GET /search/?q= answers a visitor who has no account."""

import pytest
from django.contrib.auth import get_user_model

from apps.infra.organizations_app.models import Organization
from apps.infra.project_app.models import Project


@pytest.fixture
def public_projects(db):
    owner = get_user_model().objects.create_user(
        username="writer-owner", email="writer-owner@example.com", password="x"
    )
    organization = Organization.objects.create(name="Writer Lab", slug="writer-lab")
    Project.objects.create(
        name="writer-of-one", slug="writer-one", owner=owner, visibility="public"
    )
    Project.objects.create(
        name="writer-of-a-lab",
        slug="writer-lab-project",
        owner=owner,
        org_owner=organization,
        visibility="public",
    )


def test_search_page_answers_a_visitor(client, public_projects):
    # Arrange
    query = "writer"
    # Act
    response = client.get("/search/", {"q": query})
    # Assert
    assert response.status_code == 200


def test_search_page_names_the_organization_that_owns_a_project(
    client, public_projects
):
    # Arrange
    query = "writer"
    # Act
    response = client.get("/search/", {"q": query})
    # Assert
    assert "writer-lab/writer-of-a-lab" in response.content.decode()


def test_autocomplete_names_the_organization_that_owns_a_project(
    client, public_projects
):
    # Arrange
    query = "writer-of-a-lab"
    # Act
    response = client.get("/search/api/autocomplete/", {"q": query})
    # Assert
    assert response.json()["suggestions"][0]["subtitle"] == (
        "writer-lab/writer-lab-project"
    )


def test_search_page_answers_when_nothing_matches(client, db):
    # Arrange
    query = "zzqqxx"
    # Act
    response = client.get("/search/", {"q": query})
    # Assert
    assert response.status_code == 200


@pytest.mark.parametrize(
    "setting", [{"is_public": False}, {"profile_visibility": "private"}]
)
def test_search_page_does_not_name_a_person_with_a_private_profile(
    client, db, setting
):
    # Arrange
    user = get_user_model().objects.create_user(
        username="hidden-person", email="hidden-person@example.com", password="x"
    )
    type(user.profile).objects.filter(user=user).update(**setting)
    # Act
    response = client.get("/search/", {"q": "hidden-pers"})
    # Assert
    assert "hidden-person" not in response.content.decode()


def test_search_page_finds_a_person_by_research_interest(client, db):
    # Arrange
    user = get_user_model().objects.create_user(
        username="mouse-person", email="mouse-person@example.com", password="x"
    )
    type(user.profile).objects.filter(user=user).update(
        research_interests="grid cells"
    )
    # Act
    response = client.get("/search/", {"q": "grid cells"})
    # Assert
    assert "@mouse-person" in response.content.decode()
