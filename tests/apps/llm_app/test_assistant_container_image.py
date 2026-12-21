"""The pane's SciTeX tools run on the project's own image, and say which.

Operator decision (2026-12-22): every official image version is kept; a
project runs on the version that was latest when it was created, and the UI
shows concretely which image a run used. The AI agent stays in the Hub;
only the SciTeX tools run in the container.

Operator ruling (2026-12-22, uid 3403): an own project's tools run ONLY in
the user's SciTeX Workspace on the project's image; a Workspace on another
image, a stopped one that cannot start, or a pinned version no longer kept
is the tool's visible failure, never a run elsewhere.

Real pieces only: a real user and project, real folders under tmp_path for
the kept image versions and the project's ``tools.yaml`` record, Django's
real cache, a runner that is a plain recording function and a recording
Workspace (``recording_workspace``) the real ``ensure_workspace`` reads.
"""

from __future__ import annotations

import itertools
import json
import uuid

import pytest
from django.contrib.auth.models import User
from django.test import override_settings

from apps.infra.llm_app.assistant import container_operations as co
from apps.infra.llm_app.assistant.actions import ActionContext, ActionResult, run_action
from apps.infra.llm_app.assistant.step_events import _step_events
from apps.infra.project_app.models import Project
from apps.infra.project_app.services.agent_environment import record_environment
from apps.workspace.console_app.services.user_workspace import WorkspaceUnavailable
from tests.apps.console_app.services.recording_workspace import (
    JOB,
    RUNNING,
    STOPPED,
    Workspace,
)

pytestmark = pytest.mark.django_db
_users = itertools.count()

OLD = "sandbox-20261201_090000"
NEW = f"sandbox-20261222_{uuid.uuid4().hex[:6]}"
SPEC = co.ToolSpec("figrecipe_plt_plot", "Plot.", {"type": "object", "properties": {}})
OK = co.MARK + json.dumps({"is_error": False, "content": ['{"path": "a.png"}']})


@pytest.fixture
def pane(tmp_path):
    """Two kept versions, ``current-sandbox`` at the newer, tools switched on."""
    images = (tmp_path / "singularity").resolve()
    for name in (OLD, NEW):
        (images / name).mkdir(parents=True)
    (images / "current-sandbox").symlink_to(NEW)
    with override_settings(
        BASE_DIR=tmp_path,
        SINGULARITY_IMAGE_PATH=str(images / "current-sandbox"),
        SCITEX_HUB_IMAGE_VERSIONS_DIR="",
        SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED=True,
        SCITEX_HUB_ASSISTANT_CONTAINER_GROUPS=(),
        SCITEX_HUB_ASSISTANT_APP_TOOLS={"*": ["*"]},
        SCITEX_HUB_ASSISTANT_ACTION_MODULES=(),
        SCITEX_HUB_CHAT_PROJECT_API_PACKAGES=(),
        SCITEX_API_ENABLED_OPERATIONS=(),
    ):
        yield tmp_path, images


class Recorder:
    """A runner: records the Workspace job and the image, answers with *stdout*."""

    def __init__(self, stdout: str = OK):
        self.stdout, self.jobs, self.images = stdout, [], []

    def __call__(
        self, username, inner_cmd, project_dir, timeout=300, log_callback=None,
        *, job_id, container_path=None,
    ):  # fmt: skip
        self.jobs.append(job_id)
        self.images.append(container_path)
        return {"stdout": self.stdout, "returncode": 0}


def _workspace_on(images, version: str, states=(RUNNING,)) -> Workspace:
    """The user's Workspace, started on kept *version*."""
    return Workspace(list(states), recorded=str(images / version))


def _project(base, version: str | None):
    """The user's own project ``lab`` in their home, recorded at *version*."""
    user = User.objects.create_user(f"pin-user-{next(_users)}-{uuid.uuid4().hex[:6]}")
    project = Project.objects.create(name="lab", slug="lab", owner=user)
    root = base / "data" / "users" / user.username / "proj" / "lab"
    root.mkdir(parents=True)
    if version is not None:
        record_environment(root, image={"image": "x", "version": version})
    return ActionContext(request=None, user=user, project=project, page="/apps/seri/")


def _run(base, version: str | None, recorder=None, workspace=None):
    """Run the figure tool for an own project at *version*; (result, recorder).

    *workspace* defaults to one running NEW (where ``current-sandbox`` is).
    """
    recorder = recorder or Recorder()
    workspace = workspace or Workspace(
        [RUNNING], recorded=str(base / "singularity" / NEW)
    )
    ctx = _project(base, version)
    (action,) = co.container_actions(
        ctx, catalogue=[SPEC],
        container=co.Container(runner=recorder, workspace=workspace.ensure),
    )  # fmt: skip
    return run_action(action, ctx, {}), recorder


def test_a_pinned_project_runs_its_recorded_version(pane):
    # Arrange
    base, images = pane
    # Act
    _result, recorder = _run(base, OLD, workspace=_workspace_on(images, OLD))
    # Assert
    assert recorder.images == [str(images / OLD)]


def test_a_pinned_project_runs_in_the_workspace_on_its_version(pane):
    # Arrange
    base, images = pane
    # Act
    _result, recorder = _run(base, OLD, workspace=_workspace_on(images, OLD))
    # Assert
    assert recorder.jobs == [JOB]


def test_a_pinned_older_version_on_a_newer_workspace_is_a_mismatch(pane):
    # Arrange
    base, _images = pane
    # Act
    result, _recorder = _run(base, OLD)
    # Assert
    assert result.data["reason"] == (
        f"SciTeX Workspace runs {NEW}; this project needs {OLD}."
    )


def test_a_mismatch_runs_nothing(pane):
    # Arrange
    base, _images = pane
    # Act
    _result, recorder = _run(base, OLD)
    # Assert
    assert recorder.jobs == []


def test_a_mismatch_gives_the_workspace_page(pane):
    # Arrange
    base, _images = pane
    # Act
    result, _recorder = _run(base, OLD)
    # Assert
    assert result.data["url"] == "/apps/workspace/dashboard/"


def test_a_project_on_the_workspace_s_image_runs_in_it(pane):
    # Arrange
    base, _images = pane
    # Act
    _result, recorder = _run(base, NEW)
    # Assert
    assert recorder.jobs == [JOB]


def test_a_project_without_a_record_runs_in_the_workspace_on_the_current_image(pane):
    # Arrange
    base, _images = pane
    # Act
    _result, recorder = _run(base, None)
    # Assert
    assert recorder.jobs == [JOB]


def test_the_result_says_it_ran_in_the_workspace(pane):
    # Arrange
    base, _images = pane
    # Act
    result, _recorder = _run(base, NEW)
    # Assert
    assert result.data["ran_on"] == f"ran in your SciTeX Workspace (job {JOB})"


def test_the_result_names_the_pinned_image(pane):
    # Arrange
    base, images = pane
    # Act
    result, _recorder = _run(base, OLD, workspace=_workspace_on(images, OLD))
    # Assert
    assert result.data["image"] == f"{OLD} (pinned)"


def test_a_failed_run_names_the_image_too(pane):
    # Arrange
    base, images = pane
    failing = Recorder(co.MARK + json.dumps({"is_error": True, "content": ["bad"]}))
    # Act
    result, _recorder = _run(base, OLD, failing, _workspace_on(images, OLD))
    # Assert
    assert result.data["image"] == f"{OLD} (pinned)"


def test_a_mismatch_names_the_image_too(pane):
    # Arrange
    base, _images = pane
    # Act
    result, _recorder = _run(base, OLD)
    # Assert
    assert result.data["image"] == f"{OLD} (pinned)"


def test_the_model_reads_the_image(pane):
    # Arrange
    base, images = pane
    result, _recorder = _run(base, OLD, workspace=_workspace_on(images, OLD))
    # Act
    text = result.for_model()
    # Assert
    assert f'"image": "{OLD} (pinned)"' in text


def test_the_step_s_end_event_carries_the_image():
    # Arrange
    result = ActionResult({"ok": True, "result": {}, "image": f"{OLD} (pinned)"})
    # Act
    end = next(_step_events("figrecipe_plt_plot", result, "ok", 10))
    # Assert
    assert end["image"] == f"{OLD} (pinned)"


def test_a_step_without_an_image_has_none_in_its_end_event():
    # Arrange
    result = ActionResult({"ok": True})
    # Act
    end = next(_step_events("project_list", result, "ok", 10))
    # Assert
    assert "image" not in end


# --- the catalogue of the project's image -----------------------------------


def _kept(images) -> str:
    """A kept version of this test's own, so its cached catalogue is too."""
    version = f"sandbox-20261101_{uuid.uuid4().hex[:6]}"
    (images / version).mkdir()
    return version


def test_the_pane_offers_the_tools_listed_for_the_pinned_version(pane):
    # Arrange
    base, images = pane
    version = _kept(images)
    co.store_catalogue(version, [{"name": "figrecipe_plt_plot", "schema": {}}])
    ctx = _project(base, version)
    # Act
    offered = [a.name for a in co.container_actions(ctx, container=co.Container())]
    # Assert
    assert offered == ["figrecipe_plt_plot"]


def test_a_refresh_lists_in_the_pinned_image(pane):
    # Arrange
    base, images = pane
    version = _kept(images)
    ctx = _project(base, version)
    root = base / "data" / "users" / ctx.user.username / "proj" / "lab"
    listed = Recorder(co.MARK + json.dumps([{"name": "stats_run_test"}]))
    # Act
    co.refresh_catalogue(
        ctx.user, ctx.project, root, runner=listed,
        workspace=_workspace_on(images, version).ensure,
    )  # fmt: skip
    # Assert
    assert listed.images == [str(images / version)]


def test_a_refresh_keeps_the_tools_under_the_pinned_version(pane):
    # Arrange
    base, images = pane
    version = _kept(images)
    ctx = _project(base, version)
    root = base / "data" / "users" / ctx.user.username / "proj" / "lab"
    listed = Recorder(co.MARK + json.dumps([{"name": "stats_run_test"}]))
    # Act
    co.refresh_catalogue(
        ctx.user, ctx.project, root, runner=listed,
        workspace=_workspace_on(images, version).ensure,
    )  # fmt: skip
    # Assert
    assert [t.name for t in co.catalogue(version)] == ["stats_run_test"]


def test_a_refresh_runs_in_the_workspace(pane):
    # Arrange
    base, images = pane
    version = _kept(images)
    ctx = _project(base, version)
    root = base / "data" / "users" / ctx.user.username / "proj" / "lab"
    listed = Recorder(co.MARK + json.dumps([{"name": "stats_run_test"}]))
    # Act
    co.refresh_catalogue(
        ctx.user, ctx.project, root, runner=listed,
        workspace=_workspace_on(images, version).ensure,
    )  # fmt: skip
    # Assert
    assert listed.jobs == [JOB]


def test_a_refresh_on_a_mismatched_workspace_fails_and_lists_nothing(pane):
    # Arrange
    base, images = pane
    version = _kept(images)
    ctx = _project(base, version)
    root = base / "data" / "users" / ctx.user.username / "proj" / "lab"
    listed = Recorder(co.MARK + json.dumps([{"name": "stats_run_test"}]))
    # Act
    try:
        co.refresh_catalogue(
            ctx.user, ctx.project, root, runner=listed,
            workspace=_workspace_on(images, NEW).ensure,
        )  # fmt: skip
    except WorkspaceUnavailable:
        pass
    # Assert
    assert listed.jobs == []


# --- a stopped Workspace is started first, shown as a step line -------------


def test_a_stopped_workspace_is_started_and_the_step_shows_it(pane):
    # Arrange
    base, images = pane
    workspace = _workspace_on(images, NEW, states=(STOPPED, RUNNING))
    # Act
    result, _recorder = _run(base, NEW, workspace=workspace)
    # Assert
    assert result.data["steps"][0]["label"] == "Starting SciTeX Workspace…"


def test_the_start_line_reaches_the_pane_s_step_event(pane):
    # Arrange
    base, images = pane
    workspace = _workspace_on(images, NEW, states=(STOPPED, RUNNING))
    result, _recorder = _run(base, NEW, workspace=workspace)
    # Act
    end = next(_step_events("figrecipe_plt_plot", result, "ok", 10))
    # Assert
    assert end["steps"][0]["label"] == "Starting SciTeX Workspace…"


def test_a_failed_start_is_the_tool_s_failure_with_its_reason(pane):
    # Arrange
    base, images = pane
    failed = {"state": "stopped", "failed": True, "reason": "queue full"}
    workspace = _workspace_on(images, NEW, states=(STOPPED, failed))
    # Act
    result, _recorder = _run(base, NEW, workspace=workspace)
    # Assert
    assert "queue full" in result.data["error"]


def test_a_failed_start_runs_no_tool(pane):
    # Arrange
    base, images = pane
    failed = {"state": "stopped", "failed": True, "reason": "queue full"}
    workspace = _workspace_on(images, NEW, states=(STOPPED, failed))
    # Act
    _result, recorder = _run(base, NEW, workspace=workspace)
    # Assert
    assert recorder.jobs == []


def test_a_failed_start_marks_its_step_line_failed(pane):
    # Arrange
    base, images = pane
    failed = {"state": "stopped", "failed": True, "reason": "queue full"}
    workspace = _workspace_on(images, NEW, states=(STOPPED, failed))
    # Act
    result, _recorder = _run(base, NEW, workspace=workspace)
    # Assert
    assert result.data["steps"][0]["status"] == "failed"


# --- a pinned version no longer kept -----------------------------------------


def test_a_version_no_longer_kept_is_the_tool_s_failure(pane):
    # Arrange
    base, _images = pane
    # Act
    result, _recorder = _run(base, "sandbox-20250101_000000")
    # Assert
    assert result.data["reason"] == (
        "sandbox-20250101_000000 is no longer kept; choose another version."
    )


def test_a_version_no_longer_kept_runs_nothing(pane):
    # Arrange
    base, _images = pane
    # Act
    _result, recorder = _run(base, "sandbox-20250101_000000")
    # Assert
    assert recorder.jobs == []


def test_a_version_no_longer_kept_offers_no_tools(pane):
    # Arrange
    base, _images = pane
    ctx = _project(base, "sandbox-20250101_000000")
    # Act
    offered = co.container_actions(ctx, container=co.Container())
    # Assert
    assert offered == []


def test_the_model_is_told_why_a_version_no_longer_kept_has_no_figures(pane):
    # Arrange
    base, _images = pane
    ctx = _project(base, "sandbox-20250101_000000")
    # Act
    note = co.figure_tools_note(ctx, [], container=co.Container())
    # Assert
    assert "sandbox-20250101_000000 is no longer kept" in note


# EOF
