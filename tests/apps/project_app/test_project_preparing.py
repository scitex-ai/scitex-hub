#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""An app opened while its project is still being created says "Preparing…".

Seen on dev (2026-12-06): Writer opened ~5 s after "Create project" answered
``{"error": "Writer workspace is not available"}`` as the whole page, or showed
the abstract before its claim values existed. The project row is visible from
the first save of the creation, 12-50 s before the creation finishes.

The creation now marks the row ``preparing`` until its last step, and app page
navigations to such a project get a self-reloading "Preparing your project"
page. Creation runs for real through /new/ (Blank, no Gitea configured).
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.contrib.auth.models import AnonymousUser, User
from django.db.models.signals import post_save
from django.test import RequestFactory
from django.utils import timezone

from apps.infra.project_app.middleware_preparing import preparing_project_for
from apps.infra.project_app.models import Project
from apps.infra.project_app.services.project_scope import HubProjectProvider

PASSWORD = "pw-1234567890"  # pragma: allowlist secret
HTML = "text/html,application/xhtml+xml"


@pytest.fixture
def owner(db):
    return User.objects.create_user("prep-owner", password=PASSWORD)


def _project(owner, *, preparing, age=timedelta(0)):
    project = Project.objects.create(
        name="prep-study",
        slug="prep-study",
        description="",
        owner=owner,
        preparing=preparing,
    )
    if age:
        Project.objects.filter(pk=project.pk).update(created_at=timezone.now() - age)
        project.refresh_from_db()
    return project


def _request(user, path, accept=HTML):
    request = RequestFactory().get(path, HTTP_ACCEPT=accept)
    request.user = user
    return request


@pytest.mark.django_db
def test_creation_saves_the_row_as_preparing_and_finishes_ready(
    client, settings, tmp_path
):
    # Arrange
    settings.BASE_DIR = tmp_path
    settings.GITEA_TOKEN = ""  # pragma: allowlist secret
    user = User.objects.create_user("prep-creator", password=PASSWORD)
    client.force_login(user)
    seen_at_first_save = []

    def remember(sender, instance, created, **kwargs):
        if created:
            seen_at_first_save.append(instance.preparing)

    post_save.connect(remember, sender=Project, weak=False)
    # Act
    try:
        client.post(
            "/new/",
            {
                "name": "prep-made",
                "description": "",
                "init_type": "empty",
                "project_type": "local",
                "visibility": "private",
            },
        )
    finally:
        post_save.disconnect(remember, sender=Project)
    project = Project.objects.get(owner=user, name="prep-made")
    # Assert
    assert (seen_at_first_save, project.preparing) == ([True], False)


@pytest.mark.django_db
def test_app_page_of_a_preparing_project_says_preparing(client, owner):
    # Arrange
    _project(owner, preparing=True)
    client.force_login(owner)
    # Act
    response = client.get(
        "/apps/writer/?project=prep-owner%2Fprep-study", HTTP_ACCEPT=HTML
    )
    html = response.content.decode()
    # Assert
    assert (
        response.status_code,
        'data-project-preparing="prep-study"' in html,
        "Preparing your project" in html,
        '<noscript><meta http-equiv="refresh"' in html,
        response["Cache-Control"],
    ) == (200, True, True, True, "no-store")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "path",
    [
        "/apps/writer/?project=prep-owner%2Fprep-study",
        "/prep-owner/prep-study/get-started/",
    ],
)
@pytest.mark.parametrize("preparing", [True, False])
def test_the_waiting_page_can_ask_whether_the_setup_has_ended(
    client, owner, path, preparing
):
    # Arrange
    _project(owner, preparing=preparing)
    client.force_login(owner)
    # Act
    response = client.head(path, HTTP_ACCEPT="text/html")
    # Assert
    assert ("Retry-After" in response) is preparing


@pytest.mark.django_db
@pytest.mark.parametrize("preparing, status", [(True, 200), (False, 204)])
def test_the_question_is_answered_without_making_the_apps_page(
    client, owner, preparing, status
):
    # Arrange
    _project(owner, preparing=preparing)
    client.force_login(owner)
    # Act
    response = client.head(
        "/apps/writer/?project=prep-owner%2Fprep-study",
        HTTP_ACCEPT="text/html",
        HTTP_X_PROJECT_PREPARING="ask",
    )
    # Assert
    assert (response.status_code, "Retry-After" in response) == (status, preparing)


@pytest.mark.django_db
def test_the_waiting_page_holds_words_for_a_long_wait(client, owner):
    # Arrange
    _project(owner, preparing=True)
    client.force_login(owner)
    # Act
    page = client.get(
        "/apps/writer/?project=prep-owner%2Fprep-study", HTTP_ACCEPT=HTML
    ).content.decode()
    # Assert
    assert "<p data-preparing-long hidden>" in page


@pytest.mark.django_db
@pytest.mark.parametrize(
    "path, accept",
    [
        ("/apps/writer/api/sections?project=prep-owner%2Fprep-study", "*/*"),
        ("/apps/writer/api/sections?project=prep-owner%2Fprep-study", HTML),
        ("/apps/writer/static/app.js?project=prep-owner%2Fprep-study", HTML),
        ("/prep-owner/prep-study/", HTML),
    ],
)
def test_api_static_and_non_app_requests_pass_through(owner, path, accept):
    # Arrange
    _project(owner, preparing=True)
    # Act
    held = preparing_project_for(_request(owner, path, accept))
    # Assert
    assert held is None


@pytest.mark.django_db
def test_last_visited_preparing_project_is_held_too(owner):
    # Arrange
    project = _project(owner, preparing=True)
    owner.profile.last_active_repository = project
    owner.profile.save(update_fields=["last_active_repository"])
    # Act
    held = preparing_project_for(_request(owner, "/apps/writer/"))
    # Assert
    assert held == project


@pytest.mark.django_db
@pytest.mark.parametrize(
    "preparing, age, expected",
    [
        (False, timedelta(0), False),
        (True, timedelta(hours=1), False),
        (True, timedelta(0), True),
    ],
    ids=["ready", "abandoned-creation", "preparing"],
)
def test_only_a_running_creation_is_held(owner, preparing, age, expected):
    # Arrange
    _project(owner, preparing=preparing, age=age)
    request = _request(owner, "/apps/writer/?project=prep-owner%2Fprep-study")
    # Act
    held = preparing_project_for(request)
    # Assert
    assert (held is not None) is expected


@pytest.mark.django_db
def test_anonymous_and_foreign_requests_are_not_held(owner):
    # Arrange
    _project(owner, preparing=True)
    stranger = User.objects.create_user("prep-stranger", password=PASSWORD)
    path = "/apps/writer/?project=prep-owner%2Fprep-study"
    # Act
    held = [
        preparing_project_for(_request(user, path))
        for user in (AnonymousUser(), stranger)
    ]
    # Assert
    assert held == [None, None]


@pytest.mark.django_db
def test_picker_lists_a_preparing_project_as_not_yet_available(owner):
    # Arrange
    _project(owner, preparing=True)
    # Act
    entries = HubProjectProvider().list_projects(_request(owner, "/"))
    # Assert
    assert [(e.id, e.disabled, e.disabled_reason) for e in entries] == [
        ("prep-owner/prep-study", True, "Still being set up")
    ]
