"""For somebody who cannot open a project, every address answers as if it were not there.

The walk goes over all addresses the site has, not over a list kept by hand: a
new address that takes an owner and a project, or a project's number, is walked
from its first day. Each is asked twice, for a project the viewer cannot open
and for one that does not exist. The two answers have the same status, and
neither tells the title or the description.
"""

from __future__ import annotations

import functools
import re

import pytest
from django.conf import settings
from django.db import transaction
from django.test import Client
from django.urls import URLPattern, URLResolver, get_resolver

from apps.infra.project_app.models import Project

pytestmark = [pytest.mark.django_db, pytest.mark.security]

TITLE = "Harbour Tides Quarterly"
WORDS = "Measurements nobody else has seen"
#: Long numbers, so that they are found again in an answer.
THERE, ABSENT = 73_190_042, 73_190_977
#: No word of any text holds it: "nil" was found, and replaced, in "Tournilhac".
NO_NAME = "zq7x"
#: Whether a search was answered from memory: the second question always is.
_FROM_MEMORY = re.compile(r'"cached": (true|false)')

#: How an address names the owner, the project and its number.
OWNER = {"username", "owner", "owner_username", "user", "project_owner"}
SLUG = {"slug", "project_slug", "project", "repo", "repository", "project_name"}
NUMBER = {"project_id", "project_pk", "repo_id"}

#: Development only, never in production (config/urls.py); the search for papers,
#: which asks outside services and knows no projects; and two families of one
#: view behind hundreds of addresses, for administrators only.
NOT_WALKED = re.compile(
    r"/old-direct/|scholar/(?:api/)?search(?:/|$)|^api/v1/tools/."
    f"|^{re.escape(settings.ADMIN_URL_PATH)}."
)
_ARGUMENT = re.compile(r"[<>()\[\]\\?*+|]")


def _patterns(resolver, prefix=""):
    for entry in resolver.url_patterns:
        route = prefix + _route(entry.pattern)
        if NOT_WALKED.search(route):
            continue
        if isinstance(entry, URLResolver):
            yield from _patterns(entry, route)
        elif isinstance(entry, URLPattern):
            yield route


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
                pk=THERE,
                name=TITLE,
                slug="htq",
                description=WORDS,
                owner=owner,
                visibility="private",
            )
        ]
    )
    return {"outsider": outsider}


def _ask(client, method, address, slug, number, asking=None):
    """Status, where it leads and what a program reads, without the names asked for."""

    def plain(text):
        text = text.replace(slug, "SLUG").replace(str(number), "NUMBER")
        return _FROM_MEMORY.sub('"cached": -', text)

    kind = {"content_type": "application/json"} if asking and method == "post" else {}
    response = getattr(client, method)(address, asking or {}, **kind)
    body = "" if response.streaming else response.content.decode("utf-8", "replace")
    is_json = response.get("Content-Type", "").startswith("application/json")
    return (
        response.status_code,
        plain(response.get("Location", "")),
        plain(body) if is_json else "",
        TITLE in body or WORDS in body,
    )


def _told(world, viewer, method, address_for, asking_for=lambda slug, number: None):
    """What the answer for the project gives away, compared to no project at all."""

    def ask(slug, number):
        client = Client(raise_request_exception=False)
        if viewer == "outsider":
            client.force_login(world["outsider"])
        with transaction.atomic():  # what a request changed does not reach the next
            answer = _ask(
                client,
                method,
                address_for(slug, number),
                slug,
                number,
                asking_for(slug, number),
            )
            transaction.set_rollback(True)
        return answer

    there, absent = ask("htq", THERE), ask(NO_NAME, ABSENT)
    if there == absent and not there[3]:
        return ""
    if there[0] == absent[0] and not there[3] and absent != ask(NO_NAME, ABSENT):
        return ""  # the answer holds a time or a number of its own
    return f"{there} != {absent}"[:600]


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
        "content": "text",
        "message": "text",
    }


@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize("viewer", ["signed out", "outsider"])
def test_an_address_that_names_a_project(world, viewer, method):
    # Arrange
    routes = sorted({r for r in _patterns(get_resolver()) if _fill(r, "a", "b", 1)})
    # Act
    told = {
        route: _told(
            world, viewer, method, functools.partial(_fill, route, "tide-keeper")
        )
        for route in routes
    }
    # Assert
    assert not any(told.values()), "\n".join(
        f"DIFFERS {viewer} {method} {r}: {t}" for r, t in told.items() if t
    )


@pytest.mark.parametrize(
    "viewer, method", [("signed out", "get"), ("outsider", "get"), ("outsider", "post")]
)
def test_an_address_that_is_asked_about_a_project(world, viewer, method):
    # Arrange
    routes = sorted({r for r in _patterns(get_resolver()) if not _ARGUMENT.search(r)})
    # Act
    told = {
        route: _told(
            world, viewer, method, lambda *_, r=route: "/" + r.lstrip("/"), _asking
        )
        for route in routes
    }
    # Assert
    assert not any(told.values()), "\n".join(
        f"DIFFERS {viewer} asked-{method} {r}: {t}" for r, t in told.items() if t
    )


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
