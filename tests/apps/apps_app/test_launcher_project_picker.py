#!/usr/bin/env python3
"""The signed-in launcher lets the user CHANGE the active project.

The launcher used to show the active project as a plain link. It now renders
the SDK project picker (``{% scitex_project_picker %}``), preselected on the
project the launcher's tiles carry in their ``?project=`` links, so picking
another project there is the way to switch. Real test DB, real view, no mocks.
"""

from __future__ import annotations

import re

import pytest
from django.contrib.auth import get_user_model

from apps.infra.project_app.models import Project

User = get_user_model()

PICKER = re.compile(r"<div[^>]*\bdata-stx-project-picker\b[^>]*>")


@pytest.fixture
def signed_in(db, client):
    """A signed-in user whose active project is ``picker-user/paper``."""
    # Arrange
    user = User.objects.create_user(
        username="picker-user", email="picker@example.com", password="x"
    )
    project = Project.objects.create(name="Paper", slug="paper", owner=user)
    user.profile.last_active_repository = project
    user.profile.save()
    client.force_login(user)
    return client


def test_launcher_picker_is_preselected_on_the_active_project(signed_in):
    # Arrange
    expected = 'data-current="picker-user/paper"'
    # Act
    html = signed_in.get("/").content.decode()
    # Assert
    assert expected in "".join(PICKER.findall(html))


# EOF
