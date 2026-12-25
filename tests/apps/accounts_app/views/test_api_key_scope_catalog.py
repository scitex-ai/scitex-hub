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
from apps.infra.accounts_app.services.api_key_scope_choices import (
    ASSISTANT_WRITES,
    access_choices,
    allowed_scopes,
)
from apps.infra.public_app.services import api_catalog
from tests.mfa_session import force_login_with_mfa

#: The two account-wide grants, offered as the ready choices "Read only" and
#: "Everything"; the boxes are the catalogue's.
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
    """The boxes of the page, and what its ready choices stand for."""
    html = _client(user).get(reverse("accounts_app:api_keys")).content.decode()
    ready = {
        scope
        for choice in access_choices(user)
        if f'name="access" value="{choice.id}"' in html
        for scope in choice.scopes
    }
    return set(_CHECKBOX.findall(html)) | ready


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


def _choose(user, access, scopes=()):
    response = _client(user).post(
        reverse("accounts_app:api_keys"),
        {"action": "create", "name": "k", "access": access, "scopes": list(scopes)},
        follow=True,
    )
    return APIKey.objects.filter(user=user).first(), response


def test_the_page_offers_three_ready_choices_above_the_single_boxes(member):
    # Arrange
    page = _client(member).get(reverse("accounts_app:api_keys")).content.decode()
    # Act
    radios = re.findall(r'name="access" value="([a-z]+)"( checked)?', page)
    # Assert
    assert (radios, page.index('value="single"') < page.index('name="scopes"')) == (
        [("read", " checked"), ("assistant", ""), ("everything", ""), ("single", "")],
        True,
    )


@pytest.mark.parametrize(
    "access, scopes",
    [
        ("read", ["*:read"]),
        ("assistant", ["*:read", *ASSISTANT_WRITES]),
        ("everything", ["*"]),
    ],
)
def test_a_ready_choice_gives_its_scopes_whatever_was_ticked(member, access, scopes):
    # Arrange
    ticked = ["hub:tokens:write"]
    # Act
    key, _response = _choose(member, access, ticked)
    # Assert
    assert key.scopes == scopes


def test_the_assistant_cannot_reach_keys_or_money():
    # Arrange
    kept = ("tokens", "credits", "spend-caps", "compiles", "jobs", "searches")
    # Act
    reached = [s for s in ASSISTANT_WRITES if s.split(":")[1] in kept]
    # Assert
    assert reached == []


@pytest.mark.parametrize("access", ["single", "root"])
def test_no_key_without_a_permission_or_with_an_unknown_choice(member, access):
    # Arrange
    # Act
    key, _response = _choose(member, access)
    # Assert
    assert key is None


def test_names_of_the_boxes_say_what_they_are(member):
    # Arrange
    client = _client(member)
    # Act
    html = client.get(reverse("accounts_app:api_keys")).content.decode()
    # Assert
    assert [
        w for w in ("Read docks", "start overs", "artifact openers") if w in html
    ] == []


def test_deleting_a_key_is_said_on_the_page(member):
    # Arrange
    row, _raw = APIKey.create_key(member, "old one", scopes=["*:read"])
    # Act
    page = _client(member).post(
        reverse("accounts_app:api_keys"),
        {"action": "delete", "key_id": row.pk},
        follow=True,
    )
    # Assert
    assert "old one&quot; deleted. It no longer works." in page.content.decode()


def test_the_time_of_a_key_has_a_zone_and_the_reader_s_own(member):
    # Arrange
    APIKey.create_key(member, "k", scopes=["*:read"])
    # Act
    html = _client(member).get(reverse("accounts_app:api_keys")).content.decode()
    # Assert
    assert re.search(r"<time [^>]*data-local-time>[\d-]+ [\d:]+ UTC</time>", html)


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
