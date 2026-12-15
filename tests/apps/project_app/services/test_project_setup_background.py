#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The slow last step of a creation runs after the user has landed.

Creating a "Minimal" project took 21 s on dev, about half of it the starter
analysis run. That step now continues after the redirect: the project stays
``preparing`` (apps opened meanwhile wait on "Preparing your project") and is
marked ready when the step has finished, whether it worked or not.

Real threads, real database rows; no mocks.
"""

from __future__ import annotations

import threading

import pytest
from apps.infra.project_app.services.project_setup_background import (
    finish_setup,
    wait_for_background_setup,
)
from django.contrib.auth.models import User

from apps.infra.project_app.models import Project

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def project():
    owner = User.objects.create_user("bg-owner", password="pw-1234567890")
    return Project.objects.create(
        name="bg-study", slug="bg-study", description="", owner=owner, preparing=True
    )


def _preparing(project) -> bool:
    return Project.objects.get(pk=project.pk).preparing


def test_background_step_keeps_the_project_preparing_until_it_ends(project, settings):
    # Arrange
    settings.PROJECT_SETUP_IN_BACKGROUND = True
    release = threading.Event()

    # Act
    finish_setup(project, lambda: release.wait(30))
    while_running = _preparing(project)
    release.set()
    wait_for_background_setup(timeout=30)

    # Assert
    assert (while_running, _preparing(project)) == (True, False)


def test_a_failing_background_step_still_marks_the_project_ready(project, settings):
    # Arrange
    settings.PROJECT_SETUP_IN_BACKGROUND = True

    def broken():
        raise RuntimeError("starter run exploded")

    # Act
    finish_setup(project, broken)
    wait_for_background_setup(timeout=30)

    # Assert
    assert _preparing(project) is False


def test_without_background_the_step_runs_before_returning(project, settings):
    # Arrange
    settings.PROJECT_SETUP_IN_BACKGROUND = False
    ran = []

    # Act
    finish_setup(project, lambda: ran.append(_preparing(project)))

    # Assert
    assert (ran, _preparing(project)) == ([True], False)


def test_no_step_marks_the_project_ready_at_once(project, settings):
    # Arrange
    settings.PROJECT_SETUP_IN_BACKGROUND = True

    # Act
    finish_setup(project, None)

    # Assert
    assert _preparing(project) is False
