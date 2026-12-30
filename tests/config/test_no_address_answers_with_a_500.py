"""Every address that needs no argument can be opened without a server error.

A page whose template or URL name is missing passes every import check and fails
only when somebody opens it. So this opens each of them, signed out and signed
in, the way a browser does. Which answer is right for a page (a sign-in
redirect, 404, 405, 410) is for the page's own tests; here only 500 is wrong.
"""

from __future__ import annotations

import re

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client
from django.urls import URLResolver, get_resolver

_ARGUMENT = re.compile(r"[<>()\[\]\\?*+|]")
# One view with one answer behind hundreds of generated addresses.
_FAMILIES = ("api/v1/tools/", settings.ADMIN_URL_PATH)


def _routes(patterns, prefix=""):
    for item in patterns:
        route = prefix + str(item.pattern).removeprefix("^")
        if isinstance(item, URLResolver):
            yield from _routes(item.url_patterns, route)
        else:
            yield route.removesuffix(r"\Z").removesuffix("$").replace(r"\.", ".")


def _addresses():
    found = set(_routes(get_resolver().url_patterns))
    return sorted(
        f"/{route}"
        for route in found
        if not _ARGUMENT.search(route)
        and "/old-direct/" not in route  # development only, never in production
        and not any(route.startswith(f) and route != f for f in _FAMILIES)
    )


ADDRESSES = _addresses()


def _open(client, address):
    client.raise_request_exception = False
    response = client.get(address, headers={"accept": "text/html"})
    error = getattr(response, "exc_info", None)
    return response.status_code, repr(error[1]) if error else ""


def test_the_addresses_are_found():
    # Arrange
    expected = {"/", "/pricing/", "/apps/console/", "/apps/console/editor/"}
    # Act
    missing = expected - set(ADDRESSES)
    # Assert
    assert not missing


@pytest.mark.django_db
@pytest.mark.parametrize("address", ADDRESSES)
def test_no_500_signed_out(address):
    # Arrange
    client = Client()
    # Act
    status, error = _open(client, address)
    # Assert
    assert status != 500, error


@pytest.mark.django_db
@pytest.mark.parametrize("address", ADDRESSES)
def test_no_500_signed_in(address):
    # Arrange
    client = Client()
    client.force_login(User.objects.create_user(username="opens-every-page"))
    # Act
    status, error = _open(client, address)
    # Assert
    assert status != 500, error
