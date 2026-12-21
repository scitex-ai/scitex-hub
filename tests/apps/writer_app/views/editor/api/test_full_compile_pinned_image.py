"""A full compile runs on the project's own image, and its log names it.

Operator decision (2026-12-22): a project runs on the official image version
that was latest when it was created, and the UI shows concretely which image
a run used. The allocation's instance runs the current image, so a project
pinned to an older one compiles in the local ``apptainer exec`` of it.

Real users, projects and folders (kept image versions, the project's
``tools.yaml`` record, a Writer workspace); the runner is a plain recording
function with ``run_in_user_allocation``'s signature.
"""

from __future__ import annotations

import uuid

import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from scitex_writer.workspace_layout import workspace_dir

from apps.infra.project_app.models import Project
from apps.infra.project_app.services.agent_environment import record_environment
from apps.workspace.writer_app.views.editor.api.compilation_full_job import (
    COMPILATION_JOBS,
    run_compilation_async,
)

pytestmark = pytest.mark.django_db
User = get_user_model()

OLD = "sandbox-20261201_090000"
NEW = "sandbox-20261222_090000"


class Recorder:
    """A runner: records each call, answers with a failed compile."""

    def __init__(self):
        self.calls = []

    def __call__(
        self, username, inner_cmd, project_dir, timeout=300, log_callback=None,
        *, attach=True, container_path=None,
    ):  # fmt: skip
        self.calls.append({"attach": attach, "container_path": container_path})
        return {"success": False, "returncode": 1, "stdout": "", "stderr": ""}


@pytest.fixture
def base(tmp_path):
    images = (tmp_path / "singularity").resolve()
    for name in (OLD, NEW):
        (images / name).mkdir(parents=True)
    (images / "current-sandbox").symlink_to(NEW)
    with override_settings(
        BASE_DIR=tmp_path,
        MEDIA_ROOT=str(tmp_path / "media"),
        SINGULARITY_IMAGE_PATH=str(images / "current-sandbox"),
        SCITEX_HUB_IMAGE_VERSIONS_DIR="",
    ):
        yield tmp_path, images


def _compile(base, version: str | None):
    """Compile the owner's own ``paper`` recorded at *version*; (call, log)."""
    owner = User.objects.create_user(f"pin-{uuid.uuid4().hex[:10]}")
    project = Project.objects.create(name="paper", slug="paper", owner=owner)
    root = base / "data" / "users" / owner.username / "proj" / "paper"
    workspace_dir(root).mkdir(parents=True)
    if version is not None:
        record_environment(root, image={"image": "x", "version": version})
    job_id = f"job-{uuid.uuid4().hex}"
    COMPILATION_JOBS[job_id] = {"status": "queued", "log": [], "result": None}
    recorder = Recorder()
    run_compilation_async(
        job_id, project.id, "manuscript", 60, owner.id, runner=recorder
    )
    return recorder.calls[0], COMPILATION_JOBS.pop(job_id)["log"]


def test_a_pinned_project_compiles_on_its_recorded_version(base):
    # Arrange
    tmp_path, images = base
    # Act
    call, _log = _compile(tmp_path, OLD)
    # Assert
    assert call["container_path"] == str(images / OLD)


def test_a_pinned_older_version_does_not_attach(base):
    # Arrange
    tmp_path, _images = base
    # Act
    call, _log = _compile(tmp_path, OLD)
    # Assert
    assert call["attach"] is False


def test_a_project_on_the_allocation_s_image_attaches(base):
    # Arrange
    tmp_path, _images = base
    # Act
    call, _log = _compile(tmp_path, NEW)
    # Assert
    assert call["attach"] is True


def test_the_log_names_the_pinned_image(base):
    # Arrange
    tmp_path, _images = base
    # Act
    _call, log = _compile(tmp_path, OLD)
    # Assert
    assert log[0] == f"Image: {OLD} (pinned)"


def test_the_log_names_the_current_image_without_a_record(base):
    # Arrange
    tmp_path, _images = base
    # Act
    _call, log = _compile(tmp_path, None)
    # Assert
    assert log[0] == f"Image: {NEW} (current)"


def test_the_log_says_when_the_recorded_version_is_gone(base):
    # Arrange
    tmp_path, _images = base
    # Act
    _call, log = _compile(tmp_path, "sandbox-20250101_000000")
    # Assert
    assert log[0] == f"Image: {NEW} (fallback)"
