#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/apps/apps_app/test_launcher_shows_preinstalled_mounts.py
"""An app is on the Home grid of exactly the people its mount lets in.

History. On 2026-09-14 the tiles of Cards and Agents were shown to everybody and
only their content depended on the user. On production that led an ordinary
account from the Cards tile to a 403 (2026-12-24). The grid, the search, the
sidebar and the dock now ask the mount guard's own rule
(``app_audience.unlisted_app_names``): Cards is listed for its audience, and
Agents, which refuses everybody but its listed operators itself, for those.

``SCITEX_HUB_INTERNAL_APPS_RELEASED=True`` reproduces the dev deployment, where
the non-staff user is past the release-channel gate.
"""

import pytest
from django.contrib.auth.models import User
from django.test import RequestFactory, override_settings

from apps.infra.workspace_app.registry import get_all_modules
from apps.workspace.apps_app.views.launcher import launcher_context

# Tile names come from the LEAF manifests (plugin slugs): cards is
# "scitex-cards", not the retired hub wrapper name "todo"; the agent tile is
# "agent-container", not the retired hub wrapper name "agents".
PREINSTALLED = {"scitex-cards", "agent-container"}

pytestmark = pytest.mark.skipif(
    not PREINSTALLED <= {mod.name for mod in get_all_modules()},
    reason="Cards (scitex-cards) and Agents (scitex-agent-container) are optional "
    "plugins; without both registered there is no tile to show.",
)


def _tile_names(username: str, *, is_staff: bool) -> list[str]:
    user = User.objects.create_user(username=username, is_staff=is_staff)
    request = RequestFactory().get("/apps/")
    request.user = user
    request.session = {}
    return [tile["name"] for tile in launcher_context(request)["tiles"]]


@pytest.mark.django_db
@override_settings(SCITEX_HUB_INTERNAL_APPS_RELEASED=True)
def test_grid_shows_a_plain_user_no_app_that_refuses_them():
    # Arrange
    username = "preinstalled-member"
    # Act
    names = set(_tile_names(username, is_staff=False))
    # Assert
    assert names & PREINSTALLED == set()


@pytest.mark.django_db
@override_settings(SCITEX_HUB_INTERNAL_APPS_RELEASED=True)
def test_grid_shows_cards_and_agents_to_a_listed_staff_member(monkeypatch):
    # Arrange
    monkeypatch.setenv(
        "SCITEX_AGENT_CONTAINER_LIFECYCLE_OPERATORS", "preinstalled-staff"
    )
    username = "preinstalled-staff"
    # Act
    names = set(_tile_names(username, is_staff=True))
    # Assert
    assert names & PREINSTALLED == PREINSTALLED


@pytest.mark.django_db
@override_settings(SCITEX_HUB_INTERNAL_APPS_RELEASED=True)
def test_a_plain_users_first_row_is_the_infrastructure_row():
    # Arrange
    username = "preinstalled-row"
    # Act
    first_row = _tile_names(username, is_staff=False)[:2]
    # Assert
    assert first_row == ["my_projects", "storage"]


@pytest.mark.django_db
@override_settings(SCITEX_HUB_INTERNAL_APPS_RELEASED=True)
def test_search_does_not_offer_an_app_that_refuses_the_person(client):
    # Arrange
    client.force_login(User.objects.create_user(username="searching-member"))
    # Act
    found = client.get("/api/search/", {"q": "cards"}).json()
    # Assert
    assert "/apps/cards/" not in str(found)


# EOF
