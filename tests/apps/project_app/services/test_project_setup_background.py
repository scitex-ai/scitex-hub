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
from django.contrib.auth.models import User

from apps.infra.project_app.models import Project
from apps.infra.project_app.services.project_setup_background import (
    finish_setup,
    wait_for_background_setup,
)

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


def _tree(settings, project):
    return (
        settings.BASE_DIR
        / "data"
        / "users"
        / project.owner.username
        / "proj"
        / project.slug
    )


def _step_writing_after(delete):
    """A step that deletes (like the user, mid-run), then writes its outputs."""

    def step():
        tree = delete()
        (tree / "figures").mkdir(parents=True, exist_ok=True)
        (tree / "figures" / "sample_plot.png").write_bytes(b"png")

    return step


def test_a_project_deleted_while_its_step_runs_leaves_no_tree(
    project, settings, tmp_path
):
    # Arrange
    settings.BASE_DIR = tmp_path
    settings.PROJECT_SETUP_IN_BACKGROUND = True
    tree = _tree(settings, project)
    tree.mkdir(parents=True)

    def delete():
        Project.objects.filter(pk=project.pk).delete()
        return tree

    # Act
    finish_setup(project, _step_writing_after(delete), project_dir=tree)
    wait_for_background_setup(timeout=30)

    # Assert
    assert (tree.exists(), tree.parent.is_dir()) == (False, True)


def test_an_account_deleted_while_the_step_runs_leaves_no_user_directory(
    project, settings, tmp_path
):
    # Arrange: the account deletion has already removed the user's directory.
    settings.BASE_DIR = tmp_path
    settings.PROJECT_SETUP_IN_BACKGROUND = True
    tree = _tree(settings, project)
    user_root = tree.parent.parent

    def delete():
        User.objects.filter(pk=project.owner_id).delete()
        return tree

    # Act
    finish_setup(project, _step_writing_after(delete), project_dir=tree)
    wait_for_background_setup(timeout=30)

    # Assert
    assert user_root.exists() is False


def test_a_project_that_still_exists_keeps_what_its_step_wrote(
    project, settings, tmp_path
):
    # Arrange
    settings.BASE_DIR = tmp_path
    settings.PROJECT_SETUP_IN_BACKGROUND = True
    tree = _tree(settings, project)

    # Act
    finish_setup(project, _step_writing_after(lambda: tree), project_dir=tree)
    wait_for_background_setup(timeout=30)

    # Assert
    assert (tree / "figures" / "sample_plot.png").is_file()


def test_no_step_marks_the_project_ready_at_once(project, settings):
    # Arrange
    settings.PROJECT_SETUP_IN_BACKGROUND = True

    # Act
    finish_setup(project, None)

    # Assert
    assert _preparing(project) is False
