#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""After creating a project the user has a next step (UX audit M2).

Creation used to land on a bare README viewer, and home kept showing the
"Create project" welcome with "All Projects" active. Now creation (a) makes
the new project the active project, (b) lands on the project's get-started
page with Writer / FigRecipe / Live Paper scoped to it, and (c) the launcher
shows the active project in its picker.

Creation runs for real through /new/ (Blank, no Gitea configured: the
degraded mode the view already supports), so no step is simulated.
"""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User

from apps.infra.project_app.models import Project

PASSWORD = "pw-1234567890"  # pragma: allowlist secret
NAME = "m2-study"


@pytest.fixture
def created(client, settings, tmp_path):
    """Create a project through /new/; return (client, user, project, response)."""
    settings.BASE_DIR = tmp_path
    settings.GITEA_TOKEN = ""
    user = User.objects.create_user("m2-user", password=PASSWORD)
    client.force_login(user)
    response = client.post(
        "/new/",
        {
            "name": NAME,
            "description": "",
            "init_type": "empty",
            "project_type": "local",
            "visibility": "private",
        },
    )
    project = Project.objects.filter(owner=user, name=NAME).first()
    return client, user, project, response


@pytest.mark.django_db
def test_creation_makes_the_project_active(created):
    # Arrange
    _client, user, project, _response = created
    # Act
    user.profile.refresh_from_db()
    # Assert
    assert (project is not None, user.profile.last_active_repository_id) == (
        True,
        getattr(project, "pk", None),
    )


@pytest.mark.django_db
def test_creation_lands_on_get_started(created):
    # Arrange
    _client, user, project, response = created
    # Act
    location = response.get("Location")
    # Assert
    assert location == f"/{user.username}/{project.slug}/get-started/"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "app_root", ["/apps/writer/", "/apps/figrecipe/", "/apps/live-paper/"]
)
def test_get_started_opens_each_app_in_the_project(created, app_root):
    # Arrange
    client, user, project, response = created
    expected = f'href="{app_root}?project={user.username}%2F{project.slug}"'
    # Act
    html = client.get(response["Location"]).content.decode()
    # Assert
    assert expected in html


@pytest.mark.django_db
def test_launcher_keeps_project_picker_without_repeating_get_started(created):
    # Arrange
    client, user, project, _response = created
    # Act
    html = client.get("/apps/").content.decode()
    # Assert
    assert (
        'class="launcher-active-project"' in html,
        f'data-active-project-key="{user.username}/{project.slug}"' in html,
        'id="launcher-grid"' in html,
        'data-project-next-steps="continue"' in html,
        'data-first-login-welcome="true"' in html,
    ) == (True, True, True, False, False)


@pytest.mark.django_db
def test_home_without_a_chosen_project_shows_apps_without_a_card(client):
    # Arrange
    user = User.objects.create_user("m2-new", password=PASSWORD)
    client.force_login(user)
    # Act
    html = client.get("/").content.decode()
    # Assert
    assert 'data-first-login-welcome="true"' not in html
    assert 'data-project-next-steps="continue"' not in html
    assert "data-project-choice-pending" in html
    assert 'id="launcher-grid"' in html
