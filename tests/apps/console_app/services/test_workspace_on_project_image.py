"""A run's Workspace starts, or restarts when unused, on the project's image.

Operator policy (2026-12-22): a project uses the image version it was created
with; nothing runs on another one silently. One account has one Workspace: an
unused one is restarted on the needed image and the step says so; one in use
is never stopped, and the failure names both images and what to do.

Same real pieces as ``test_user_workspace``: users, projects, kept versions
under tmp_path, the recording Workspace. No mocks.
"""

from __future__ import annotations

import uuid

import pytest
from django.contrib.auth.models import User
from django.test import override_settings
from django.utils import translation

from apps.infra.project_app.models import Project
from apps.infra.project_app.services.agent_environment import (
    project_image,
    record_environment,
)
from apps.workspace.console_app.services import user_workspace as uw
from tests.apps.console_app.services.recording_workspace import (
    JOB,
    RUNNING,
    STARTING,
    STOPPED,
    Runner,
    Workspace,
)

pytestmark = pytest.mark.django_db

OLD = "sac-scitex-2026-1025-090159"
NEW = "sac-scitex-2026-1222-064419"


@pytest.fixture
def base(tmp_path):
    images = (tmp_path / "images").resolve()
    images.mkdir()
    for name in (OLD, NEW):
        (images / f"{name}.sif").write_bytes(b"SIF")
    (images / "current-sandbox").symlink_to(f"{NEW}.sif")
    with (
        override_settings(
            BASE_DIR=tmp_path,
            SINGULARITY_IMAGE_PATH=str(images / "current-sandbox"),
            SCITEX_HUB_IMAGE_VERSIONS_DIR="",
            SCITEX_HUB_SLURM_IMAGE_VERSIONS_DIR="/node/images",
            SCITEX_HUB_WORKSPACE_START_TIMEOUT_SECONDS=30,
        ),
        translation.override("en"),
    ):
        yield tmp_path, images


def _run(base, workspace: Workspace, version: str):
    """A run in a new project recorded at *version*: (events, failure, steps)."""
    tmp_path, _images = base
    user = User.objects.create_user(f"wp-{uuid.uuid4().hex[:10]}")
    project = Project.objects.create(name="lab", slug="lab", owner=user)
    root = tmp_path / "data" / "users" / user.username / "proj" / "lab"
    root.mkdir(parents=True)
    record_environment(root, image={"image": "x", "version": version})
    steps, failure = [], None
    try:
        uw.run_for_project(
            user, project, root, ["true"], image=project_image(root), timeout=30,
            runner=Runner(workspace.events), workspace=workspace.ensure,
            on_progress=steps.append,
        )  # fmt: skip
    except uw.WorkspaceUnavailable as exc:
        failure = exc
    return workspace.events, failure, steps


def _on(images, version: str, states, **kwargs) -> Workspace:
    return Workspace(states, recorded=str(images / f"{version}.sif"), **kwargs)


# --- none running ------------------------------------------------------------


def test_a_project_on_an_older_version_starts_the_workspace(base):
    # Arrange
    workspace = _on(base[1], OLD, [STOPPED, STARTING, RUNNING])
    # Act
    events, _failure, _steps = _run(base, workspace, OLD)
    # Assert
    assert events == ["start", ("run", JOB)]


def test_a_project_with_an_empty_version_runs_on_the_shared_image(base):
    # Arrange
    workspace = _on(base[1], NEW, [STOPPED, RUNNING])
    # Act
    events, _failure, _steps = _run(base, workspace, "")
    # Assert
    assert events == ["start", ("run", JOB)]


# --- running on another image, unused ----------------------------------------


def _unused(images, restarts_on: str = OLD) -> Workspace:
    return _on(
        images, NEW, [RUNNING, STARTING, RUNNING],
        busy="", restarts_on=str(images / f"{restarts_on}.sif"),
    )  # fmt: skip


def test_an_unused_workspace_is_restarted_on_the_needed_image(base):
    # Arrange
    workspace = _unused(base[1])
    # Act
    events, _failure, _steps = _run(base, workspace, OLD)
    # Assert
    assert events == ["restart", ("run", JOB)]


def test_the_restart_says_which_images(base):
    # Arrange
    workspace = _unused(base[1])
    # Act
    _events, _failure, steps = _run(base, workspace, OLD)
    # Assert
    assert steps == [f"Restarting SciTeX Workspace on {OLD} (it ran {NEW})…"]


def test_a_restart_that_ends_on_another_image_runs_nothing(base):
    # Arrange: someone else's start won the race
    workspace = _unused(base[1], restarts_on=NEW)
    # Act
    events, _failure, _steps = _run(base, workspace, OLD)
    # Assert
    assert events == ["restart"]


# --- running on another image, in use ----------------------------------------


@pytest.mark.parametrize("busy", ["terminal", "run", "job", "starting", "program", "unchecked"])
def test_a_workspace_in_use_is_not_restarted(base, busy):
    # Arrange
    workspace = _on(base[1], NEW, [RUNNING], busy=busy)
    # Act
    events, _failure, _steps = _run(base, workspace, OLD)
    # Assert
    assert events == []


def test_a_workspace_in_use_fails_naming_both_images(base):
    # Arrange
    workspace = _on(base[1], NEW, [RUNNING], busy="terminal")
    # Act
    _events, failure, _steps = _run(base, workspace, OLD)
    # Assert
    assert failure.reason == f"SciTeX Workspace runs {NEW}; this project needs {OLD}."


def test_an_open_terminal_is_the_reason_and_stop_the_fix(base):
    # Arrange
    workspace = _on(base[1], NEW, [RUNNING], busy="terminal")
    # Act
    _events, failure, _steps = _run(base, workspace, OLD)
    # Assert
    assert failure.fix == (
        "It is in use (a terminal is connected to it or was used within the last "
        "5 minutes), so it was not restarted. Stop it on the Workspace page, then "
        f"run this again: it starts on {OLD}."
    )


def test_a_running_program_is_named(base):
    # Arrange
    workspace = _on(base[1], NEW, [RUNNING], busy="program")
    workspace.programs = ["R", "python3"]
    # Act
    _events, failure, _steps = _run(base, workspace, OLD)
    # Assert
    assert "(a program is running in it: R, python3)" in failure.fix


def test_a_recent_run_says_to_try_again(base):
    # Arrange
    workspace = _on(base[1], NEW, [RUNNING], busy="run")
    # Act
    _events, failure, _steps = _run(base, workspace, OLD)
    # Assert
    assert failure.fix == (
        "It is in use (it was started or used within the last minute), so "
        f"it was not restarted. Try again in a minute: once unused, it restarts "
        f"on {OLD}."
    )


# --- what the running one is known to run ------------------------------------


def test_a_record_of_the_shared_link_does_not_name_a_version(base):
    # Arrange: started while the Hub could not see the images
    images = base[1]
    workspace = Workspace(
        [RUNNING, RUNNING], recorded=str(images / "current-sandbox"),
        busy="", restarts_on=str(images / f"{NEW}.sif"),
    )  # fmt: skip
    # Act
    events, _failure, _steps = _run(base, workspace, NEW)
    # Assert
    assert events == ["restart", ("run", JOB)]


def test_restarting_an_unrecorded_workspace_names_the_needed_image(base):
    # Arrange
    images = base[1]
    workspace = Workspace(
        [RUNNING, RUNNING], recorded="",
        busy="", restarts_on=str(images / f"{NEW}.sif"),
    )  # fmt: skip
    # Act
    _events, _failure, steps = _run(base, workspace, NEW)
    # Assert
    assert steps == [
        f"Restarting SciTeX Workspace on {NEW} (it ran an unrecorded image)…"
    ]
