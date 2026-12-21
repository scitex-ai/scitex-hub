#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Project picker for page navigations to project-scope plugin apps.

UX audit B3 (2026-12-04): with "All Projects" active, ``/apps/writer/`` and
``/apps/figrecipe/`` (no ``?project=``) answered a bare JSON 404
``{"error": "Project not available"}``. The generic mount guard now renders
an in-shell picker for HTML navigations of EVERY project-scope app, and API
or XHR requests keep the leaf's JSON.
"""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from apps.infra.project_app.models import Project
from apps.workspace.apps_app.services.plugin_guards import policy_from_manifest

User = get_user_model()
PASSWORD = "TestPass123!"  # pragma: allowlist secret
HTML = "text/html,application/xhtml+xml"

#: Both apps named in the audit: Writer declares ``requires_project``,
#: FigRecipe only ``scope: "project"`` — the picker must cover both.
PROJECT_APP_PAGES = ["/apps/writer/", "/apps/figrecipe/"]


@pytest.fixture
def unchosen_client(db):
    """A signed-in user who owns a project but has chosen none ("All Projects")."""
    owner = User.objects.create_user(username="picker-owner", password=PASSWORD)
    Project.objects.create(
        slug="picker-study", owner=owner, name="picker-study", visibility="private"
    )
    owner.profile.last_active_repository = None
    owner.profile.save(update_fields=["last_active_repository"])
    client = Client()
    client.login(username="picker-owner", password=PASSWORD)
    return client


@pytest.mark.parametrize("app_path", PROJECT_APP_PAGES)
def test_navigation_without_project_renders_picker(unchosen_client, app_path):
    # Arrange
    accept = HTML
    # Act
    response = unchosen_client.get(app_path, HTTP_ACCEPT=accept)
    # Assert
    assert (response.status_code, b'data-pick-project="true"' in response.content) == (
        200,
        True,
    ), response.content[:300]


@pytest.mark.parametrize("app_path", PROJECT_APP_PAGES)
def test_picker_links_each_project_back_to_the_same_app(unchosen_client, app_path):
    # Arrange
    expected = f'href="{app_path}?project=picker-owner%2Fpicker-study"'
    # Act
    response = unchosen_client.get(app_path, HTTP_ACCEPT=HTML)
    # Assert
    assert expected in response.content.decode()


def test_picker_offers_create_project_that_returns_here(unchosen_client):
    # Arrange
    expected = 'href="/new/?next=%2Fapps%2Fwriter%2F"'
    # Act
    response = unchosen_client.get("/apps/writer/", HTTP_ACCEPT=HTML)
    # Assert
    assert expected in response.content.decode()


def test_picker_replaces_unreachable_project_and_keeps_other_params(
    unchosen_client,
):
    # Arrange
    url = "/apps/writer/?doc=main&project=someone%2Felse"
    # Act
    response = unchosen_client.get(url, HTTP_ACCEPT=HTML)
    # Assert
    assert (
        "/apps/writer/?doc=main&amp;project=picker-owner%2Fpicker-study"
        in response.content.decode()
    )


def test_api_request_without_project_keeps_leaf_json(unchosen_client):
    # Arrange
    accept = "application/json"
    # Act
    response = unchosen_client.get("/apps/writer/", HTTP_ACCEPT=accept)
    # Assert
    assert (response.status_code, response.json()) == (
        404,
        {"error": "Project not available"},
    )


def test_navigation_with_chosen_project_reaches_the_leaf(unchosen_client):
    # Arrange
    url = "/apps/writer/?project=picker-owner/picker-study"
    # Act
    response = unchosen_client.get(url, HTTP_ACCEPT=HTML)
    # Assert
    assert b'data-pick-project="true"' not in response.content


@pytest.mark.django_db
def test_user_without_any_project_goes_to_create_and_back():
    # Arrange
    User.objects.create_user(username="picker-empty", password=PASSWORD)
    client = Client()
    client.login(username="picker-empty", password=PASSWORD)
    # Act
    response = client.get("/apps/figrecipe/", HTTP_ACCEPT=HTML)
    # Assert
    assert (response.status_code, response.get("Location")) == (
        302,
        "/new/?next=%2Fapps%2Ffigrecipe%2F",
    )


def test_project_scope_manifest_requires_project():
    # Arrange
    manifest = {"scope": "project", "mount_policy": {"login_required": True}}
    # Act
    policy = policy_from_manifest(manifest)
    # Assert
    assert policy == {"login_required": True, "requires_project": True}


def test_user_scope_manifest_does_not_require_project():
    # Arrange
    manifest = {"scope": "user", "mount_policy": {"login_required": True}}
    # Act
    policy = policy_from_manifest(manifest)
    # Assert
    assert policy == {"login_required": True}


def test_manifest_without_policy_stays_ungoverned():
    # Arrange
    manifest = {"scope": "project"}
    # Act
    policy = policy_from_manifest(manifest)
    # Assert
    assert policy == {}
