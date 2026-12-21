#!/usr/bin/env python3
# -*- coding: utf-8 -*-
""" "New project" started from an app returns to that app with the project open.

Seen on dev (card hub-spec-gaps-seri-run5-20261221): a user who started a
project from /apps/seri/ landed on the project's page, not back in the app,
and the app's project got the generic samples (data/sample.csv, the starter
figure) mixed into data/, which holds primary sources only (2026-12-16).

``/new/?next=<local path>`` now carries the app path through the form and,
after the creation, redirects there with ``?project=<owner>/<slug>``, the
parameter app pages already read. A ``next`` that could leave the site is
ignored. A ``next`` into an app means no sample files.

Real view, real database, real template packages (no Gitea configured).
"""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import RequestFactory, override_settings

from apps.infra.project_app.services.first_project_samples import SAMPLE_RELPATHS
from apps.infra.project_app.services.project_setup_background import (
    wait_for_background_setup,
)
from apps.infra.project_app.services.return_to_app import new_project_url

pytestmark = pytest.mark.django_db(transaction=True)

#: A URL configuration without the project_create route (as the landing
#: page tests use), for the link helper's fallback.
urlpatterns = []

BLANK = {
    "name": "seri-study",
    "description": "",
    "init_type": "empty",
    "project_type": "local",
    "visibility": "private",
}
MINIMAL = {
    **BLANK,
    "init_type": "template",
    "template_type": "minimal",
    "init_scitex": "true",
}
#: Every generic sample a Minimal project may receive, the run's figure included.
SAMPLE_FILES = (*SAMPLE_RELPATHS, "figures/sample_plot.yaml")


@pytest.fixture
def user(client, settings, tmp_path):
    settings.BASE_DIR = tmp_path
    settings.GITEA_TOKEN = ""
    settings.PROJECT_SETUP_IN_BACKGROUND = True
    user = User.objects.create_user("seri-user", password="pw-1234567890")
    client.force_login(user)
    yield user
    wait_for_background_setup(timeout=240)


def _project_dir(settings, user, slug):
    return settings.BASE_DIR / "data" / "users" / user.username / "proj" / slug


def _samples_on_disk(settings, user):
    root = _project_dir(settings, user, "seri-study")
    return [rel for rel in SAMPLE_FILES if (root / rel).exists()]


def test_valid_next_redirects_to_the_app_with_the_project_open(client, user):
    # Arrange
    form = {**BLANK, "next": "/apps/seri/?tab=runs"}

    # Act
    response = client.post("/new/", form)

    # Assert
    assert (response.status_code, response["Location"]) == (
        302,
        "/apps/seri/?tab=runs&project=seri-user%2Fseri-study",
    )


def test_next_replaces_a_project_already_in_the_app_path(client, user):
    # Arrange
    form = {**BLANK, "next": "/apps/seri/?project=other%2Fold"}

    # Act
    response = client.post("/new/", form)

    # Assert
    assert response["Location"] == "/apps/seri/?project=seri-user%2Fseri-study"


@pytest.mark.parametrize(
    "next_url",
    ["https://evil.example/", "//evil.example/", "/\\evil.example/", "apps/seri/"],
)
def test_next_that_could_leave_the_site_is_ignored(client, user, next_url):
    # Arrange
    form = {**BLANK, "next": next_url}

    # Act
    response = client.post("/new/", form)

    # Assert
    assert response["Location"] == "/seri-user/seri-study/get-started/"


def test_without_next_the_redirect_is_unchanged(client, user):
    # Arrange
    form = dict(BLANK)

    # Act
    response = client.post("/new/", form)

    # Assert
    assert response["Location"] == "/seri-user/seri-study/get-started/"


def test_app_next_gives_the_project_no_sample_files(client, user, settings):
    # Arrange
    form = {**MINIMAL, "next": "/apps/seri/"}

    # Act
    client.post("/new/", form)
    wait_for_background_setup(timeout=240)

    # Assert
    assert _samples_on_disk(settings, user) == []


def test_without_next_a_minimal_project_still_gets_its_samples(client, user, settings):
    # Arrange
    form = dict(MINIMAL)

    # Act
    client.post("/new/", form)
    wait_for_background_setup(timeout=240)

    # Assert
    assert _samples_on_disk(settings, user) == list(SAMPLE_FILES)


def test_form_carries_a_valid_next_into_its_post(client, user):
    # Arrange
    expected = (
        '<input type="hidden" name="next" id="create-next" value="/apps/seri/" />'
    )

    # Act
    html = client.get("/new/?next=/apps/seri/").content.decode()

    # Assert
    assert expected in html


def test_form_drops_an_external_next(client, user):
    # Arrange
    url = "/new/?next=https://evil.example/"

    # Act
    html = client.get(url).content.decode()

    # Assert
    assert 'id="create-next"' not in html


def test_form_shown_again_after_an_error_keeps_next(client, user):
    # Arrange
    form = {**BLANK, "name": "", "next": "/apps/seri/"}

    # Act
    html = client.post("/new/", form).content.decode()

    # Assert
    assert (
        '<input type="hidden" name="next" id="create-next" value="/apps/seri/" />'
        in html
    )


def test_shell_new_project_link_on_an_app_page_returns_to_it():
    # Arrange
    request = RequestFactory().get("/apps/seri/", {"tab": "runs", "project": "a/b"})

    # Act
    url = new_project_url(request)

    # Assert
    assert url == "/new/?next=%2Fapps%2Fseri%2F%3Ftab%3Druns"


def test_shell_new_project_link_off_an_app_page_is_plain():
    # Arrange
    request = RequestFactory().get("/chat/")

    # Act
    url = new_project_url(request)

    # Assert
    assert url == "/new/"


@override_settings(ROOT_URLCONF=__name__)
def test_shell_new_project_link_without_the_route_falls_back_to_new():
    # Arrange
    request = RequestFactory().get("/apps/seri/")

    # Act
    url = new_project_url(request)

    # Assert
    assert url == "/new/?next=%2Fapps%2Fseri%2F"
