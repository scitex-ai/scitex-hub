"""A list with other people's projects names those that its viewer can open.

One small world: a laboratory with a head (administrator) and two members, and
somebody outside. The first member has a private, a shared (with the second
member) and a public project of their own; the laboratory has a private and a
public one.
"""

import pytest
from django.test import Client

from apps.infra.organizations_app.models import Organization, OrganizationMembership
from apps.infra.project_app.models import Project, ProjectMembership
from apps.infra.social_app.models import RepositoryStar

pytestmark = pytest.mark.django_db

OF_THE_MEMBER = ("own-private", "own-shared", "own-public")
OF_THE_LAB = ("lab-private", "lab-public")


@pytest.fixture
def world(django_user_model):
    people = {
        name: django_user_model.objects.create_user(
            f"{name}-person", email=f"{name}@example.org"
        )
        for name in ("head", "first", "second", "outsider")
    }
    lab = Organization.objects.create(name="Example Lab", slug="example-lab")
    for name, role in (("head", "admin"), ("first", "member"), ("second", "member")):
        OrganizationMembership.objects.create(
            organization=lab, user=people[name], role=role
        )
    # bulk_create: the rows only, no repository is made for them.
    Project.objects.bulk_create(
        [
            Project(
                name=slug,
                slug=slug,
                description=f"about {slug}",
                owner=people["first"] if slug.startswith("own") else people["head"],
                org_owner=lab if slug.startswith("lab") else None,
                visibility="public" if slug.endswith("public") else "private",
            )
            for slug in OF_THE_MEMBER + OF_THE_LAB
        ]
    )
    ProjectMembership.objects.create(
        project=Project.objects.get(slug="own-shared"), user=people["second"]
    )
    return people


def _client(world, name):
    client = Client()
    if name != "signed out":
        client.force_login(world[name])
    return client


def _named(response):
    page = response.content.decode()
    return {slug for slug in OF_THE_MEMBER + OF_THE_LAB if slug in page}


@pytest.mark.parametrize(
    "viewer, expected",
    [
        ("first", {*OF_THE_MEMBER, *OF_THE_LAB}),
        ("second", {"own-shared", "own-public", *OF_THE_LAB}),
        ("head", {"own-public", *OF_THE_LAB}),
        ("outsider", {"own-public", "lab-public"}),
        ("signed out", {"own-public", "lab-public"}),
    ],
)
def test_the_page_of_an_organisation(world, viewer, expected):
    # Arrange
    client = _client(world, viewer)
    # Act
    response = client.get("/example-lab/")
    # Assert
    assert _named(response) == expected


@pytest.mark.parametrize(
    "viewer, expected",
    [
        ("first", set(OF_THE_MEMBER)),
        ("second", {"own-shared", "own-public"}),
        ("head", {"own-public"}),
        ("signed out", {"own-public"}),
    ],
)
def test_the_page_of_starred_projects(world, viewer, expected, rf):
    # Arrange
    from django.contrib.auth.models import AnonymousUser

    from apps.infra.project_app.views.users.stars import user_stars

    for slug in OF_THE_MEMBER:
        RepositoryStar.objects.create(
            user=world["first"], project=Project.objects.get(slug=slug)
        )
    request = rf.get("/first-person/?tab=stars")
    request.user = AnonymousUser() if viewer == "signed out" else world[viewer]
    # Act
    response = user_stars(request, "first-person")
    # Assert
    assert _named(response) == expected


@pytest.mark.parametrize("slug", ["own-private", "not-there"])
@pytest.mark.parametrize("action", ["star", "unstar"])
def test_starring_needs_a_project_one_can_open(world, slug, action):
    # Arrange
    client = _client(world, "outsider")
    # Act
    response = client.post(f"/social/api/{action}/first-person/{slug}/")
    # Assert
    assert response.status_code == 404


def test_a_public_project_can_be_starred(world):
    # Arrange
    client = _client(world, "outsider")
    # Act
    response = client.post("/social/api/star/first-person/own-public/")
    # Assert
    assert response.json()["star_count"] == 1


@pytest.mark.parametrize(
    "viewer, slug, status",
    [
        ("signed out", "own-private", 404),
        ("signed out", "not-there", 404),
        ("signed out", "own-public", 200),
        ("outsider", "own-private", 404),
        ("second", "own-shared", 200),
    ],
)
def test_who_starred_a_project(world, viewer, slug, status):
    # Arrange
    client = _client(world, viewer)
    # Act
    response = client.get(f"/social/api/stargazers/first-person/{slug}/")
    # Assert
    assert response.status_code == status


@pytest.mark.parametrize("slug", ["own-private", "not-there"])
def test_the_numbers_of_a_project_one_cannot_open(world, slug):
    # Arrange
    client = _client(world, "outsider")
    # Act
    response = client.get(f"/first-person/{slug}/api/stats/")
    # Assert
    assert response.status_code == 404


@pytest.mark.parametrize("page", ["/social/explore/?tab=users"])
def test_the_number_beside_a_person_counts_public_projects(world, page):
    # Arrange
    client = _client(world, "outsider")
    # Act
    response = client.get(page)
    # Assert
    assert {u.username: u.repo_count for u in response.context["users"]}[
        "first-person"
    ] == 1


@pytest.mark.parametrize(
    "viewer, expected",
    [("first", 3), ("second", 2), ("outsider", 1), ("signed out", 1)],
)
def test_the_page_a_person_wrote_about_themselves(world, viewer, expected, rf):
    # Arrange
    from django.contrib.auth.models import AnonymousUser

    from apps.infra.project_app.views.users.profile import user_bio_page

    request = rf.get("/first-person/first-person/")
    request.user = AnonymousUser() if viewer == "signed out" else world[viewer]
    # Act
    response = user_bio_page(request, "first-person")
    # Assert
    assert len(_named(response)) == expected


@pytest.mark.parametrize("viewer", ["head", "outsider"])
def test_the_search_finds_what_the_viewer_can_open(world, viewer):
    # Arrange
    from apps.infra.search_app.views import search_repositories

    # Act
    found = search_repositories("own-", current_user=world[viewer])
    # Assert
    assert [project["slug"] for project in found] == ["own-public"]
