#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The API keys page offers, and the server accepts, exactly the admitted scopes.

Both the page's checkboxes and the server-side allowlist come from the
admitted-operation catalogue (``api_catalog.catalog()``, the source of
/llms.txt). These tests read the catalogue themselves and compare it with
what the page renders and what a POST is allowed to mint, so the three can
never drift apart again (the page once offered ``scholar:bibtex-entries:write``
while the server refused it, and offered no way to grant
``hub:spend-caps:write`` short of full access).

Real Django test DB, real users, real keys; no mocks.
"""

from __future__ import annotations

import re

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.infra.accounts_app.models import APIKey
from apps.infra.accounts_app.services.api_key_scope_choices import allowed_scopes
from apps.infra.public_app.services import api_catalog
from tests.mfa_session import force_login_with_mfa

#: The two account-wide grants the page always offers besides the catalogue.
ACCOUNT_WIDE = {"*:read", "*"}
#: Scopes only operators (staff) may mint.
STAFF_ONLY = {"mcp"}

_CHECKBOX = re.compile(r'<input type="checkbox"\s+name="scopes"\s+value="([^"]+)"')


def _catalog_scopes():
    """Every scope an admitted, non-public operation requires."""
    return {
        entry["auth"]["scope"]
        for section in api_catalog.catalog()["packages"]
        for entry in section["operations"]
        if not entry["auth"]["public"]
    }


def _client(user):
    """A signed-in client; staff complete the MFA step their sessions need."""
    client = Client()
    if user.is_staff:
        force_login_with_mfa(client, user)
    else:
        client.force_login(user)
    return client


def _page_scopes(user):
    html = _client(user).get(reverse("accounts_app:api_keys")).content.decode()
    return set(_CHECKBOX.findall(html))


def _create(user, scopes):
    """POST the settings form; return (created key or None, messages)."""
    response = _client(user).post(
        reverse("accounts_app:api_keys"),
        {"action": "create", "name": "k", "scopes": scopes},
        follow=True,
    )
    messages = [str(m) for m in response.context["messages"]]
    return APIKey.objects.filter(user=user).first(), messages


@pytest.fixture
def member(db):
    return User.objects.create_user(username="scope-member")


@pytest.fixture
def operator(db):
    return User.objects.create_user(username="scope-operator", is_staff=True)


# --------------------------------------------------------------------------
# One source: page == allowlist == catalogue
# --------------------------------------------------------------------------


def test_catalogue_has_write_scopes_to_offer(db):
    # Arrange
    # Act
    writes = {s for s in _catalog_scopes() if s.endswith(":write")}
    # Assert: the comparison below is not vacuous
    assert {"hub:spend-caps:write", "scholar:bibtex-entries:write"} <= writes


def test_member_page_offers_exactly_the_catalogue_scopes(member):
    # Arrange
    expected = _catalog_scopes() | ACCOUNT_WIDE
    # Act
    offered = _page_scopes(member)
    # Assert
    assert offered == expected


def test_member_allowlist_is_exactly_the_catalogue_scopes(member):
    # Arrange
    expected = _catalog_scopes() | ACCOUNT_WIDE
    # Act
    allowed = allowed_scopes(member)
    # Assert
    assert allowed == expected


def test_operator_page_and_allowlist_add_only_the_staff_scopes(operator):
    # Arrange
    expected = _catalog_scopes() | ACCOUNT_WIDE | STAFF_ONLY
    # Act
    offered, allowed = _page_scopes(operator), allowed_scopes(operator)
    # Assert
    assert (offered, allowed) == (expected, expected)


def test_member_page_hides_staff_scopes(member):
    # Arrange
    # Act
    offered = _page_scopes(member)
    # Assert
    assert offered & STAFF_ONLY == set()


def test_default_read_scope_is_preselected(member):
    # Arrange
    # Act
    html = _client(member).get(reverse("accounts_app:api_keys")).content.decode()
    # Assert
    assert re.search(r'value="\*:read"\s+checked', html)


def test_scopes_are_grouped_under_their_package_title(member):
    # Arrange
    scholar = api_catalog.package("scitex-scholar")
    # Act
    html = _client(member).get(reverse("accounts_app:api_keys")).content.decode()
    # Assert
    assert scholar["title"] in html


# --------------------------------------------------------------------------
# Accepted: every admitted scope
# --------------------------------------------------------------------------


def test_every_catalogue_scope_is_accepted(member):
    # Arrange
    scopes = sorted(_catalog_scopes())
    # Act
    key, messages = _create(member, scopes)
    # Assert
    assert (key is not None and sorted(key.scopes), messages[-1:]) == (
        scopes,
        ['API key "k" created successfully!'],
    )


@pytest.mark.parametrize(
    "scope", ["scholar:bibtex-entries:write", "hub:spend-caps:write"]
)
def test_previously_unselectable_write_scope_is_accepted(member, scope):
    # Arrange
    # Act
    key, _messages = _create(member, [scope])
    # Assert
    assert key is not None and key.scopes == [scope]


def test_operator_may_mint_the_staff_scope(operator):
    # Arrange
    # Act
    key, _messages = _create(operator, ["mcp"])
    # Assert
    assert key is not None and key.scopes == ["mcp"]


# --------------------------------------------------------------------------
# Rejected: anything not admitted (self penetration test)
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "scope",
    [
        "nope:things:write",  # unknown package
        "hub:not-a-resource:write",  # unknown resource of a real package
        "*:write",  # a wildcard the page never offers
        "hub:*",  # package wildcard
        "mcp",  # operator-only legacy grant, crafted by a member
        "api",  # operator-only legacy grant, crafted by a member
        "",  # empty value
    ],
)
def test_member_crafted_scope_is_rejected(member, scope):
    # Arrange
    # Act
    key, messages = _create(member, [scope])
    # Assert
    assert (key, any("Unknown scope(s)" in m for m in messages)) == (None, True)


def test_one_crafted_scope_rejects_the_whole_key(member):
    # Arrange: a valid scope smuggling an operator one
    scopes = ["hub:projects:read", "mcp"]
    # Act
    key, _messages = _create(member, scopes)
    # Assert
    assert key is None


if __name__ == "__main__":
    import os

    pytest.main([os.path.abspath(__file__)])
