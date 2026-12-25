"""An organisation's project opens under the organisation's address everywhere."""

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.infra.organizations_app.models import Organization
from apps.infra.project_app.models import Project, ProjectSlugHistory
from apps.infra.project_app.services.project_scope import find_accessible_project

PAGES = (
    "",
    "pulls/",
    "issues/",
    "review/",
    "settings/",
    "api/stats/",
    "api/file-tree/",
)


@pytest.fixture
def lab(db):
    return Organization.objects.create(name="Address Lab", slug="address-lab")


@pytest.fixture
def owner(db):
    return User.objects.create_user("address-owner")


@pytest.fixture
def project(lab, owner):
    return Project.objects.create(
        name="paper", slug="paper", owner=owner, org_owner=lab, visibility="private"
    )


def _status(user, address):
    client = Client(raise_request_exception=False)
    client.force_login(user)
    return client.get(address).status_code


@pytest.mark.parametrize("part", PAGES)
def test_a_page_answers_under_both_addresses_alike(project, owner, part):
    # Arrange
    expected = _status(owner, f"/address-owner/paper/{part}")
    # Act
    status = _status(owner, f"/address-lab/paper/{part}")
    # Assert
    assert status == expected


def test_the_list_of_pull_requests_opens_under_the_organisation(project, owner):
    # Arrange
    address = "/address-lab/paper/pulls/"
    # Act
    status = _status(owner, address)
    # Assert
    assert status == 200


@pytest.mark.parametrize("part", PAGES)
def test_a_stranger_gets_the_answer_for_a_project_that_is_not_there(project, part):
    # Arrange
    stranger = User.objects.create_user("address-stranger")
    expected = _status(stranger, f"/address-lab/nothing/{part}")
    # Act
    status = _status(stranger, f"/address-lab/paper/{part}")
    # Assert
    assert status == expected


@pytest.mark.parametrize("key", ["address-lab/paper", "address-lab~paper"])
def test_an_app_finds_the_project_by_the_organisations_address(project, owner, key):
    # Arrange
    user = owner
    # Act
    found = find_accessible_project(user, key)
    # Assert
    assert found == project


def test_a_stranger_does_not_find_it_by_the_organisations_address(project):
    # Arrange
    stranger = User.objects.create_user("address-stranger")
    # Act
    found = find_accessible_project(stranger, "address-lab/paper")
    # Assert
    assert found is None


def test_the_older_of_two_projects_with_one_name_has_the_address(lab, owner):
    # Arrange
    for person in (owner, User.objects.create_user("address-second")):
        Project.objects.create(
            name="shared",
            slug="shared",
            owner=person,
            org_owner=lab,
            visibility="public",
        )
    # Act
    page = Client(raise_request_exception=False).get("/address-lab/shared/pulls/")
    # Assert
    assert page.context["project"].owner == owner


def test_an_old_name_leads_on_under_the_organisations_address(project, owner):
    # Arrange
    ProjectSlugHistory.objects.create(project=project, owner=owner, old_slug="draft")
    client = Client()
    client.force_login(owner)
    # Act
    response = client.get("/address-lab/draft/")
    # Assert
    assert response["Location"] == "/address-owner/paper/"
