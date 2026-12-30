"""To anybody without access, a private project answers like one that does not exist."""

import re

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import URLPattern, URLResolver, get_resolver

from apps.infra.project_app.models import Project

OWNER, SLUG, NONE = "like-none-owner", "like-none-paper", "like-none-nothing"

#: What stands for the other parts of an address (nothing of this exists).
PARTS = {
    "int": "1",
    "path": "data/file.txt",
    "slug": "main",
    "str": "main",
    "uuid": "00000000-0000-4000-8000-000000000000",
}


def _routes(patterns, before=""):
    for entry in patterns:
        route = before + str(entry.pattern)
        if isinstance(entry, URLResolver):
            yield from _routes(entry.url_patterns, route)
        elif isinstance(entry, URLPattern) and "<slug:slug>" in route:
            yield route


def _address(route, slug):
    route = route.replace("<str:username>", OWNER).replace("<slug:slug>", slug)
    return "/" + re.sub(r"<(?:(\w+):)?\w+>", lambda m: PARTS[m[1] or "str"], route)


ROUTES = sorted(
    {
        route
        for route in _routes(get_resolver().url_patterns)
        if route.startswith("<str:username>/<slug:slug>/")
        and not re.search(r"[\^$(\\]", route)
    }
)


@pytest.fixture
def private_project(db):
    owner = User.objects.create_user(OWNER)
    return Project.objects.create(
        name=SLUG, slug=SLUG, owner=owner, visibility="private"
    )


def _answer(client, route, slug):
    response = client.get(_address(route, slug))
    body = b"" if response.streaming else response.content
    return (
        response.status_code,
        response.get("Location", "").replace(slug, "SLUG"),
        body.decode("utf-8", "replace").replace(slug, "SLUG")
        if response.get("Content-Type", "").startswith("application/json")
        else "",
    )


@pytest.mark.parametrize("signed_in", [False, True], ids=["visitor", "somebody else"])
@pytest.mark.parametrize("route", ROUTES)
def test_a_private_project_answers_like_none(private_project, route, signed_in):
    # Arrange
    client = Client(raise_request_exception=False)
    if signed_in:
        client.force_login(User.objects.create_user("like-none-other"))
    expected = _answer(client, route, NONE)
    # Act
    answer = _answer(client, route, SLUG)
    # Assert
    assert answer == expected


def test_the_addresses_are_all_of_a_projects():
    # Arrange
    pages = ("api/file-tree/", "settings/", "archive.zip", "review/")
    # Act
    asked = {route.removeprefix("<str:username>/<slug:slug>/") for route in ROUTES}
    # Assert
    assert asked.issuperset(pages)
