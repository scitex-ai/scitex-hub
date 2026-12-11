#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Home's "Continue with <owner/project>" is one slim, dismissible row.

Operator 2026-12-12: the onboarding panel was too big, always there, and had
no x. It now shows only to a newcomer with at most one project, is a single
row naming ``owner/name``, and the x persists per user on the server.
"""

from __future__ import annotations

import re
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from apps.infra.project_app.models import Project

PASSWORD = "pw-1234567890"  # pragma: allowlist secret
ROW = 'data-project-next-steps="continue"'


def _user_with_projects(client, settings, tmp_path, names, *, joined_days_ago=0):
    settings.BASE_DIR = tmp_path
    settings.GITEA_TOKEN = ""
    user = User.objects.create_user("row-user", password=PASSWORD)
    if joined_days_ago:
        user.date_joined = timezone.now() - timedelta(days=joined_days_ago)
        user.save(update_fields=["date_joined"])
    client.force_login(user)
    for name in names:
        client.post(
            "/new/",
            {
                "name": name,
                "description": "",
                "init_type": "empty",
                "project_type": "local",
                "visibility": "private",
            },
        )
    return user


@pytest.mark.django_db
def test_a_newcomer_with_one_project_sees_the_row(client, settings, tmp_path):
    # Arrange
    _user_with_projects(client, settings, tmp_path, ["row-one"])
    # Act
    html = client.get("/apps/").content.decode()
    # Assert
    assert (ROW in html, "Continue with row-user/row-one" in html) == (True, True)


@pytest.mark.django_db
def test_the_row_is_hidden_for_established_projects(client, settings, tmp_path):
    # Arrange
    _user_with_projects(client, settings, tmp_path, ["row-a", "row-b"])
    # Act
    html = client.get("/apps/").content.decode()
    # Assert
    assert ROW not in html


@pytest.mark.django_db
def test_the_row_is_hidden_for_an_old_account(client, settings, tmp_path):
    # Arrange
    _user_with_projects(client, settings, tmp_path, ["row-old"], joined_days_ago=90)
    # Act
    html = client.get("/apps/").content.decode()
    # Assert
    assert ROW not in html


@pytest.mark.django_db
def test_the_row_has_a_labelled_dismiss_button(client, settings, tmp_path):
    # Arrange
    _user_with_projects(client, settings, tmp_path, ["row-x"])
    # Act
    html = client.get("/apps/").content.decode()
    # Assert
    assert re.search(r'continue-row-dismiss"[^>]*aria-label="Dismiss"', html), (
        "the x must carry the accessible label Dismiss"
    )


@pytest.mark.django_db
def test_dismissal_persists_per_user_on_the_server(client, settings, tmp_path):
    # Arrange
    _user_with_projects(client, settings, tmp_path, ["row-gone"])
    # Act
    response = client.post("/apps/getting-started/dismiss-continue/")
    html = client.get("/apps/").content.decode()
    # Assert
    assert (response.status_code, ROW in html) == (302, False)


@pytest.mark.django_db
def test_dismissal_does_not_hide_another_users_row(client, settings, tmp_path):
    # Arrange
    _user_with_projects(client, settings, tmp_path, ["row-mine"])
    client.post("/apps/getting-started/dismiss-continue/")
    client.logout()
    other = User.objects.create_user("row-other", password=PASSWORD)
    client.force_login(other)
    client.post(
        "/new/",
        {
            "name": "row-theirs",
            "description": "",
            "init_type": "empty",
            "project_type": "local",
            "visibility": "private",
        },
    )
    # Act
    html = client.get("/apps/").content.decode()
    # Assert
    assert ROW in html


@pytest.mark.django_db
def test_dismiss_requires_post(client, settings, tmp_path):
    # Arrange
    _user_with_projects(client, settings, tmp_path, ["row-get"])
    # Act
    response = client.get("/apps/getting-started/dismiss-continue/")
    # Assert
    assert response.status_code == 405


def test_the_row_stays_one_slim_line():
    # Arrange
    from pathlib import Path

    css = (
        Path(__file__).resolve().parents[3]
        / "static/shared/css/components/continue-project-row.css"
    ).read_text()
    # Act
    summary = re.search(r"> summary \{[^}]*min-height:\s*(\d+)px", css)
    # Assert
    assert (summary is not None, int(summary.group(1)) <= 44) == (True, True)


@pytest.mark.django_db
def test_the_row_starts_collapsed(client, settings, tmp_path):
    # Arrange
    _user_with_projects(client, settings, tmp_path, ["row-fold"])
    # Act
    html = client.get("/apps/").content.decode()
    # Assert
    assert (
        '<details class="launcher-project-shortcuts" data-project-next-steps="continue">'
        in html
    )


def test_the_row_css_has_no_ancestor_has_selector():
    # Arrange
    from pathlib import Path

    css = (
        Path(__file__).resolve().parents[3]
        / "static/shared/css/components/continue-project-row.css"
    ).read_text()
    # Act
    uses_has = ":has(" in css
    # Assert
    assert uses_has is False


# EOF
