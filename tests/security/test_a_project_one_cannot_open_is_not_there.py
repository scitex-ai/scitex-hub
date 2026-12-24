"""For somebody who cannot open a project, every address answers as if it were not there.

The walk goes over all addresses the site has, not over a list kept by hand: a
new address that takes an owner and a project, or a project's number, is walked
from its first day. Each is asked twice, for a project the viewer cannot open
and for one that does not exist. The two answers have the same status, and
neither tells the title or the description.
"""

from __future__ import annotations

import re

import pytest
from django.test import Client
from django.urls import URLPattern, URLResolver, get_resolver

from apps.infra.project_app.models import Project

pytestmark = [pytest.mark.django_db, pytest.mark.security]

TITLE = "Harbour Tides Quarterly"
WORDS = "Measurements nobody else has seen"

#: How an address names the owner, the project and its number.
OWNER = {"username", "owner", "owner_username", "user", "project_owner"}
SLUG = {"slug", "project_slug", "project", "repo", "repository", "project_name"}
NUMBER = {"project_id", "project_pk", "repo_id"}

_ARGUMENT = re.compile(r"[<>()\[\]\\?*+|]")


def _patterns(resolver, prefix=""):
    for entry in resolver.url_patterns:
        if isinstance(entry, URLResolver):
            yield from _patterns(entry, prefix + _route(entry.pattern))
        elif isinstance(entry, URLPattern):
            yield prefix + _route(entry.pattern)


def _route(pattern) -> str:
    """``path()`` routes as they are; a regular expression with its groups named."""
    route = getattr(pattern, "_route", None)
    if route is not None:
        return str(route)
    text = str(pattern).lstrip("^").rstrip("$").rstrip("\\Z")
    return re.sub(r"\(\?P<(\w+)>[^()]*(?:\([^()]*\)[^()]*)*\)", r"<\1>", text)


def _fill(route: str, owner: str, slug: str, number) -> str | None:
    """The address for one project, or ``None`` if it names none."""
    names = re.findall(r"<(?:(\w+):)?(\w+)>", route)
    named = {name for _kind, name in names}
    if not (named & NUMBER or (named & OWNER and named & SLUG)):
        return None

    def value(match):
        kind, name = match.group(1), match.group(2)
        if name in OWNER:
            return owner
        if name in SLUG:
            return slug
        if name in NUMBER:
            return str(number)
        if kind == "int":
            return "1"
        if kind == "uuid":
            return "00000000-0000-4000-8000-000000000000"
        return "README.md" if kind == "path" else "main"

    return "/" + re.sub(r"<(?:(\w+):)?(\w+)>", value, route)


@pytest.fixture
def world(django_user_model):
    owner = django_user_model.objects.create_user("tide-keeper", email="k@example.org")
    outsider = django_user_model.objects.create_user("passer-by", email="p@example.org")
    # bulk_create: the row only, no repository is made for it.
    Project.objects.bulk_create(
        [
            Project(
                name=TITLE,
                slug="htq",
                description=WORDS,
                owner=owner,
                visibility="private",
            )
        ]
    )
    return {"outsider": outsider, "project": Project.objects.get(slug="htq")}


def _answer(client, method, address, slug, number, data=None):
    """Status, where it leads and what a program reads, without the names asked for."""

    def plain(text):
        return text.replace(slug, "SLUG").replace(str(number), "NUMBER")

    response = getattr(client, method)(address, data or {})
    body = "" if response.streaming else response.content.decode("utf-8", "replace")
    is_json = response.get("Content-Type", "").startswith("application/json")
    told = TITLE in body or WORDS in body
    return (
        response.status_code,
        plain(response.get("Location", "")),
        plain(body) if is_json else "",
        told,
    )


def _client(world, viewer):
    client = Client(raise_request_exception=False)
    if viewer == "outsider":
        client.force_login(world["outsider"])
    return client


def _told(ask, number):
    """How the answer for the project differs from the one for no project, or ""."""
    answer = ask("htq", number)
    other = ask("nil", number + 1_000)
    if other[2] != ask("nil", number + 1_000)[2]:  # a time or a number of the call
        answer, other = (a[:2] + ("",) + a[3:] for a in (answer, other))
    return "" if answer == other and not answer[3] else f"{answer} != {other}"


@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize("viewer", ["signed out", "outsider"])
def test_an_address_that_names_a_project(world, viewer, method):
    # Arrange
    client = _client(world, viewer)
    routes = [r for r in _patterns(get_resolver()) if _fill(r, "a", "b", 1)]
    # Act
    told = {}
    for route in sorted(set(routes)):
        told[route] = _told(
            lambda slug, number: _answer(
                client,
                method,
                _fill(route, "tide-keeper", slug, number),
                slug,
                number,
            ),
            world["project"].pk,
        )
    differs = [
        f"DIFFERS {viewer} {method} {r}: {t}"[:600] for r, t in told.items() if t
    ]
    # Assert
    assert not differs, "\n".join(differs)


def _asking(slug, number):
    """A project named in the question instead of in the address."""
    return {
        "project": f"tide-keeper/{slug}",
        "project_id": number,
        "username": "tide-keeper",
        "owner": "tide-keeper",
        "slug": slug,
        "project_slug": slug,
        "q": "Harbour",
        "path": "README.md",
    }


@pytest.mark.parametrize("viewer", ["signed out", "outsider"])
def test_an_address_that_is_asked_about_a_project(world, viewer):
    # Arrange
    client = _client(world, viewer)
    routes = [r for r in _patterns(get_resolver()) if not _ARGUMENT.search(r)]
    # Act
    told = {}
    for route in sorted(set(routes)):
        told[route] = _told(
            lambda slug, number: _answer(
                client,
                "get",
                "/" + route.lstrip("/"),
                slug,
                number,
                _asking(slug, number),
            ),
            world["project"].pk,
        )
    differs = [f"DIFFERS {viewer} asked {r}: {t}"[:600] for r, t in told.items() if t]
    # Assert
    assert not differs, "\n".join(differs)


def test_the_walk_finds_the_addresses():
    # Arrange
    star = "social/api/star/<str:username>/<slug:slug>/"
    # Act
    address = _fill(star, "a", "b", 1)
    # Assert
    assert (address, star in set(_patterns(get_resolver()))) == (
        "/social/api/star/a/b/",
        True,
    )
