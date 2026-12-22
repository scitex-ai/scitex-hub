"""A full compile runs on the project's own image, in the user's SciTeX Workspace.

Operator decision (2026-12-22): a project runs on the official image version
that was latest when it was created, and the UI shows concretely which image
a run used. Operator ruling the same day (uid 3403, "no odd fallbacks"): an
own project compiles ONLY in the user's SciTeX Workspace on that image; a
stopped Workspace is started first (the log says so), and every reason it
cannot run there is the compile's failure, never a run elsewhere.

Real users, projects and folders (kept image versions, the project's
``tools.yaml`` record, a Writer workspace); the runner is a plain recording
function with ``run_in_user_allocation``'s signature and the Workspace a
recording one (``recording_workspace``) the real ``ensure_workspace`` reads.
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
from tests.apps.console_app.services.recording_workspace import (
    JOB,
    RUNNING,
    STOPPED,
    Workspace,
)

pytestmark = pytest.mark.django_db
User = get_user_model()

OLD = "sandbox-20261201_090000"
NEW = "sandbox-20261222_090000"
GONE = "sandbox-20250101_000000"


class Recorder:
    """A runner: records each call, answers with a failed compile."""

    def __init__(self):
        self.calls = []

    def __call__(
        self, username, inner_cmd, project_dir, timeout=300, log_callback=None,
        *, job_id, container_path=None,
    ):  # fmt: skip
        self.calls.append({"job_id": job_id, "container_path": container_path})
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


def _compile(base, version: str | None, running_on: str = NEW, states=(RUNNING,)):
    """Compile the owner's own ``paper`` recorded at *version*.

    The user's Workspace answers *states* and was started on *running_on*.
    Returns (recorder, job): the runner's calls and the job's final record.
    """
    tmp_path, images = base
    owner = User.objects.create_user(f"pin-{uuid.uuid4().hex[:10]}")
    project = Project.objects.create(name="paper", slug="paper", owner=owner)
    root = tmp_path / "data" / "users" / owner.username / "proj" / "paper"
    workspace_dir(root).mkdir(parents=True)
    if version is not None:
        record_environment(root, image={"image": "x", "version": version})
    job_id = f"job-{uuid.uuid4().hex}"
    COMPILATION_JOBS[job_id] = {"status": "queued", "log": [], "result": None}
    recorder = Recorder()
    workspace = Workspace(list(states), recorded=str(images / running_on))
    run_compilation_async(
        job_id, project.id, "manuscript", 60, owner.id, runner=recorder,
        workspace=workspace.ensure,
    )  # fmt: skip
    return recorder, COMPILATION_JOBS.pop(job_id)


def test_a_pinned_project_compiles_on_its_recorded_version(base):
    # Arrange
    _tmp, images = base
    # Act
    recorder, _job = _compile(base, OLD, running_on=OLD)
    # Assert
    assert recorder.calls[0]["container_path"] == str(images / OLD)


def test_a_project_on_the_workspace_s_image_compiles_in_it(base):
    # Arrange: the fixtures above
    # Act
    recorder, _job = _compile(base, NEW)
    # Assert
    assert recorder.calls[0]["job_id"] == JOB


def test_a_pinned_older_version_on_a_newer_workspace_is_a_failed_compile(base):
    # Arrange: the fixtures above
    # Act
    _recorder, job = _compile(base, OLD, running_on=NEW)
    # Assert
    assert job["result"]["error"].startswith(
        f"SciTeX Workspace runs {NEW}; this project needs {OLD}."
    )


def test_a_mismatch_compiles_nowhere(base):
    # Arrange: the fixtures above
    # Act
    recorder, _job = _compile(base, OLD, running_on=NEW)
    # Assert
    assert recorder.calls == []


def test_the_log_names_the_pinned_image(base):
    # Arrange: the fixtures above
    # Act
    _recorder, job = _compile(base, OLD, running_on=OLD)
    # Assert
    assert job["log"][0] == f"Image: {OLD} (pinned)"


def test_the_log_names_the_current_image_without_a_record(base):
    # Arrange: the fixtures above
    # Act
    _recorder, job = _compile(base, None)
    # Assert
    assert job["log"][0] == f"Image: {NEW} (current)"


def test_the_log_says_it_ran_in_the_workspace(base):
    # Arrange: the fixtures above
    # Act
    _recorder, job = _compile(base, NEW)
    # Assert
    assert f"Ran: ran in your SciTeX Workspace (job {JOB})" in job["log"]


def test_a_recorded_version_gone_is_a_failed_compile_with_the_reason(base):
    # Arrange: the fixtures above
    # Act
    _recorder, job = _compile(base, GONE)
    # Assert
    assert job["result"]["error"].startswith(
        f"{GONE} is no longer kept; choose another version."
    )


def test_a_recorded_version_gone_compiles_nowhere(base):
    # Arrange: the fixtures above
    # Act
    recorder, _job = _compile(base, GONE)
    # Assert
    assert recorder.calls == []


def test_a_stopped_workspace_is_started_and_the_log_says_so(base):
    # Arrange: the fixtures above
    # Act
    _recorder, job = _compile(base, NEW, states=(STOPPED, RUNNING))
    # Assert
    assert "Starting SciTeX Workspace…" in job["log"]


def test_a_started_workspace_then_compiles(base):
    # Arrange: the fixtures above
    # Act
    recorder, _job = _compile(base, NEW, states=(STOPPED, RUNNING))
    # Assert
    assert recorder.calls[0]["job_id"] == JOB


def test_a_failed_start_is_a_failed_compile_with_its_reason(base):
    # Arrange
    failed = {"state": "stopped", "failed": True, "reason": "queue full"}
    # Act
    _recorder, job = _compile(base, NEW, states=(STOPPED, failed))
    # Assert
    assert "queue full" in job["result"]["error"]


def test_a_failed_start_compiles_nowhere(base):
    # Arrange
    failed = {"state": "stopped", "failed": True, "reason": "queue full"}
    # Act
    recorder, _job = _compile(base, NEW, states=(STOPPED, failed))
    # Assert
    assert recorder.calls == []
