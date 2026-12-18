#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Creating a "Minimal" project answers before its starter analysis has run.

Seen on dev (2026-12-15): "Create" on /new/ took 21.4 s, about 10 s of it the
starter analysis that draws the sample figure. The user now lands on the
project's next-steps page as soon as the files and repository exist; the page
says it is almost ready and reloads itself, the apps opened from it wait on
"Preparing your project", and the run finishes in the background.

A second submit of the same form (double click, a resent POST) lands on the
project the first one is making instead of failing with "already exists".

Real view, real template packages, real starter run (no Gitea configured).
"""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User

from apps.infra.project_app.models import Project
from apps.infra.project_app.services.project_setup_background import (
    wait_for_background_setup,
)

pytestmark = pytest.mark.django_db(transaction=True)

FORM = {
    "name": "first-study",
    "description": "",
    "init_type": "template",
    "template_type": "minimal",
    "project_type": "local",
    "visibility": "private",
    "init_scitex": "true",
}


@pytest.fixture
def user(client, settings, tmp_path):
    settings.BASE_DIR = tmp_path
    settings.GITEA_TOKEN = ""
    settings.PROJECT_SETUP_IN_BACKGROUND = True
    user = User.objects.create_user("bg-creator", password="pw-1234567890")
    client.force_login(user)
    yield user
    wait_for_background_setup(timeout=240)


def _project_dir(settings, user, slug):
    return settings.BASE_DIR / "data" / "users" / user.username / "proj" / slug


def test_minimal_creation_answers_before_the_starter_run_finishes(
    client, user, settings
):
    # Arrange
    figure = "figures/sample_plot.yaml"

    # Act
    response = client.post("/new/", FORM)
    project = Project.objects.get(owner=user, name="first-study")
    at_redirect = (project.preparing, project.slug)
    wait_for_background_setup(timeout=240)
    project.refresh_from_db()
    root = _project_dir(settings, user, project.slug)

    # Assert
    assert (
        response.status_code,
        response["Location"],
        at_redirect,
        project.preparing,
        (root / figure).is_file(),
    ) == (
        302,
        f"/{user.username}/first-study/get-started/",
        (True, "first-study"),
        False,
        True,
    )


def test_next_steps_page_says_almost_ready_while_preparing(client, user):
    # Arrange
    Project.objects.create(
        name="prep-landing", slug="prep-landing", owner=user, preparing=True
    )

    # Act
    html = client.get(f"/{user.username}/prep-landing/get-started/").content.decode()

    # Assert
    assert (
        "data-project-preparing" in html,
        'http-equiv="refresh"' in html,
        "prep-landing is almost ready" in html,
        "prep-landing is ready" in html,
    ) == (True, True, True, False)


def test_next_steps_page_says_ready_once_prepared(client, user):
    # Arrange
    Project.objects.create(
        name="done-landing", slug="done-landing", owner=user, preparing=False
    )

    # Act
    html = client.get(f"/{user.username}/done-landing/get-started/").content.decode()

    # Assert
    assert (
        "data-project-preparing" in html,
        'http-equiv="refresh"' in html,
        "done-landing is ready" in html,
    ) == (False, False, True)


def test_a_repeated_submit_lands_on_the_project_being_made(client, user):
    # Arrange: the first submit's project, still being made.
    Project.objects.create(
        name="first-study", slug="first-study", owner=user, preparing=True
    )

    # Act
    response = client.post("/new/", FORM)

    # Assert
    assert (
        response.status_code,
        response["Location"],
        Project.objects.filter(owner=user, name="first-study").count(),
    ) == (302, f"/{user.username}/first-study/get-started/", 1)


def test_a_finished_project_of_the_same_name_is_still_refused(client, user):
    # Arrange
    Project.objects.create(
        name="first-study", slug="first-study", owner=user, preparing=False
    )

    # Act
    response = client.post("/new/", FORM)

    # Assert
    assert (
        response.status_code,
        "already have a project named" in response.content.decode(),
    ) == (200, True)
