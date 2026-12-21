"""An own project's SciTeX tools run only in the user's SciTeX Workspace.

Operator ruling 2026-12-22 (uid 3403): "no stopgaps, no odd fallbacks; can't
is can't, failure is failure" (design:
``GITIGNORED/design-workspace-per-owner-no-fallback.md``). A run attaches to
the Workspace running the project's image, starts a stopped one first, and
otherwise fails with the reason; it never falls back to the Hub server's
``apptainer exec``. Organisation and collaborator projects have no Workspace
yet: they run on the Hub server and say so.

Real users, projects and folders under tmp_path (kept image versions and
``current-sandbox``); the Workspace is a recording stand-in with the parts of
``user_workspace.Parts`` (its states in order, its job, the image recorded at
its start), the runner a recording function with ``run_in_user_allocation``'s
signature, and for the real runner the fake SLURM toolkit on PATH
(``conftest.fake_slurm``). No mocks.
"""

from __future__ import annotations

import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import override_settings
from django.utils import translation

from apps.infra.organizations_app.models import Organization
from apps.infra.project_app.models import Project, ProjectMembership
from apps.infra.project_app.services.agent_environment import (
    project_image,
    record_environment,
)
from apps.workspace.console_app.services import user_workspace as uw
from apps.workspace.console_app.services.apptainer_runner import (
    run_in_user_allocation,
)
from tests.apps.console_app.services.recording_workspace import (
    JOB,
    RUNNING,
    STARTING,
    STOPPED,
    Runner,
    Workspace,
)

pytestmark = pytest.mark.django_db

OLD = "sandbox-20261201_090000"
NEW = "sandbox-20261222_090000"


@pytest.fixture
def base(tmp_path):
    """Kept versions OLD and NEW, ``current-sandbox`` at NEW."""
    images = (tmp_path / "singularity").resolve()
    for name in (OLD, NEW):
        (images / name).mkdir(parents=True)
    (images / "current-sandbox").symlink_to(NEW)
    with (
        override_settings(
            BASE_DIR=tmp_path,
            SINGULARITY_IMAGE_PATH=str(images / "current-sandbox"),
            SCITEX_HUB_IMAGE_VERSIONS_DIR="",
            SCITEX_HUB_WORKSPACE_START_TIMEOUT_SECONDS=30,
        ),
        translation.override("en"),
    ):
        yield tmp_path, images


def _own(base_dir: Path, version: str | None = NEW):
    """A new user's own project ``lab`` in their home, recorded at *version*."""
    user = User.objects.create_user(f"ws-{uuid.uuid4().hex[:10]}")
    project = Project.objects.create(name="lab", slug="lab", owner=user)
    root = base_dir / "data" / "users" / user.username / "proj" / "lab"
    root.mkdir(parents=True)
    if version is not None:
        record_environment(root, image={"image": "x", "version": version})
    return user, project, root


def _run(base, workspace: Workspace, version: str | None = NEW, runner=None):
    """``run_for_project`` for an own project; the runner or the failure."""
    tmp_path, images = base
    user, project, root = _own(tmp_path, version)
    runner = runner or Runner(workspace.events)
    try:
        uw.run_for_project(
            user, project, root, ["true"], image=project_image(root), timeout=30,
            runner=runner, workspace=workspace.ensure,
        )  # fmt: skip
    except uw.WorkspaceUnavailable as exc:
        return runner, exc
    return runner, None


def _failure(base, workspace: Workspace, version: str | None = NEW):
    _runner, exc = _run(base, workspace, version)
    assert exc is not None, "the run was expected to fail"
    return exc


# --- a Workspace running the project's image --------------------------------


def test_a_workspace_on_the_project_s_image_is_attached_to(base):
    # Arrange
    _tmp, images = base
    workspace = Workspace([RUNNING], recorded=str(images / NEW))
    # Act
    runner, _exc = _run(base, workspace)
    # Assert
    assert runner.events == [("run", JOB)]


# --- no Workspace running: start it, wait, run there ------------------------


def test_a_stopped_workspace_is_started_then_the_tool_runs_there(base):
    # Arrange
    _tmp, images = base
    workspace = Workspace([STOPPED, STARTING, RUNNING], recorded=str(images / NEW))
    # Act
    runner, _exc = _run(base, workspace)
    # Assert
    assert runner.events == ["start", ("run", JOB)]


def test_the_start_is_announced_as_a_step_line(base):
    # Arrange
    tmp_path, images = base
    user, project, root = _own(tmp_path)
    workspace = Workspace([STOPPED, RUNNING], recorded=str(images / NEW))
    shown = []
    # Act
    uw.ensure_workspace(
        user, project, project_image(root), on_progress=shown.append,
        parts=workspace.parts(),
    )  # fmt: skip
    # Assert
    assert shown == ["Starting SciTeX Workspace…"]


@pytest.fixture
def compiled_catalogs():
    """``locale/**/*.po`` compiled to ``.mo`` (gitignored), as the i18n tests do."""
    script = Path(__file__).resolve().parents[4] / "scripts/i18n/compile_catalogs.py"
    subprocess.run([sys.executable, str(script)], cwd=script.parents[2], check=True)
    translation.trans_real._translations.clear()
    yield
    translation.trans_real._translations.clear()


def test_the_start_line_is_japanese_for_a_japanese_user(compiled_catalogs):
    # Arrange
    language = "ja"
    # Act
    with translation.override(language):
        label = uw.starting_label()
    # Assert
    assert label == "SciTeX Workspace（作業環境）を起動中…"


def test_a_workspace_already_starting_is_waited_for_not_started_again(base):
    # Arrange
    _tmp, images = base
    workspace = Workspace([STARTING, RUNNING], recorded=str(images / NEW))
    # Act
    runner, _exc = _run(base, workspace)
    # Assert
    assert runner.events == [("run", JOB)]


def test_a_failed_start_shows_its_reason(base):
    # Arrange
    reason = "sbatch: error: QOSMaxSubmitJobPerUserLimit"
    workspace = Workspace([STOPPED, {"state": "stopped", "failed": True,
                                     "reason": reason}])  # fmt: skip
    # Act
    exc = _failure(base, workspace)
    # Assert
    assert reason in exc.message


def test_a_failed_start_runs_nothing_anywhere(base):
    # Arrange
    workspace = Workspace([STOPPED, {"state": "stopped", "failed": True,
                                     "reason": "queue full"}])  # fmt: skip
    # Act
    runner, _exc = _run(base, workspace)
    # Assert
    assert ("run", JOB) not in runner.events and ("run", None) not in runner.events


def test_a_start_refused_before_it_began_runs_nothing(base):
    # Arrange
    _tmp, images = base

    class Refused(Workspace):
        def start(self, user, project):
            raise uw.WorkspaceUnavailable("Your monthly spending cap is reached.")

    workspace = Refused([STOPPED])
    # Act
    runner, _exc = _run(base, workspace)
    # Assert
    assert runner.events == []


def test_a_start_that_never_finishes_times_out_visibly(base):
    # Arrange
    workspace = Workspace([STOPPED, STARTING])
    # Act
    exc = _failure(base, workspace)
    # Assert
    assert exc.reason == "Your SciTeX Workspace did not start within 30 s."


def test_the_start_wait_is_the_configured_time(base):
    # Arrange
    workspace = Workspace([STOPPED, STARTING])
    # Act
    with override_settings(SCITEX_HUB_WORKSPACE_START_TIMEOUT_SECONDS=12):
        exc = _failure(base, workspace)
    # Assert
    assert "12 s" in exc.reason


# --- a Workspace on another image, or without a record ----------------------


def test_a_workspace_on_another_image_is_a_visible_mismatch(base):
    # Arrange
    _tmp, images = base
    workspace = Workspace([RUNNING], recorded=str(images / OLD))
    # Act
    exc = _failure(base, workspace)
    # Assert
    assert exc.reason == f"SciTeX Workspace runs {OLD}; this project needs {NEW}."


def test_a_mismatch_says_to_restart_on_the_project_s_image(base):
    # Arrange
    _tmp, images = base
    workspace = Workspace([RUNNING], recorded=str(images / OLD))
    # Act
    exc = _failure(base, workspace)
    # Assert
    assert exc.fix == f"Restart the Workspace on {NEW}."


def test_a_mismatch_gives_the_workspace_page(base):
    # Arrange
    _tmp, images = base
    workspace = Workspace([RUNNING], recorded=str(images / OLD))
    # Act
    exc = _failure(base, workspace)
    # Assert
    assert exc.url == "/apps/workspace/dashboard/"


def test_a_busy_workspace_on_another_image_is_not_restarted(base):
    # Arrange
    _tmp, images = base
    workspace = Workspace([RUNNING], recorded=str(images / OLD))
    # Act
    runner, _exc = _run(base, workspace)
    # Assert
    assert runner.events == []


def test_a_workspace_without_an_image_record_must_be_restarted(base):
    # Arrange
    workspace = Workspace([RUNNING], recorded="")
    # Act
    exc = _failure(base, workspace)
    # Assert
    assert exc.reason == (
        "The SciTeX Workspace was started before image recording; restart it."
    )


def test_a_workspace_without_a_record_runs_nothing(base):
    # Arrange
    workspace = Workspace([RUNNING], recorded="")
    # Act
    runner, _exc = _run(base, workspace)
    # Assert
    assert runner.events == []


def test_a_project_pinned_to_an_older_version_cannot_start_a_workspace(base):
    # Arrange
    workspace = Workspace([STOPPED])
    # Act
    exc = _failure(base, workspace, version=OLD)
    # Assert
    assert exc.reason == (
        f"A SciTeX Workspace starts on {NEW} only; this project needs {OLD}."
    )


def test_a_project_pinned_to_an_older_version_starts_nothing(base):
    # Arrange
    workspace = Workspace([STOPPED])
    # Act
    _run(base, workspace, version=OLD)
    # Assert
    assert workspace.events == []


# --- own projects never take the Hub server's apptainer exec ----------------


def test_an_own_project_runs_through_srun_into_the_workspace(base, fake_slurm):
    # Arrange
    _tmp, images = base
    workspace = Workspace([RUNNING], recorded=str(images / NEW))
    # Act
    _run(base, workspace, runner=run_in_user_allocation)
    # Assert
    assert fake_slurm.calls("srun")[0]["argv"][:2] == ["--overlap", f"--jobid={JOB}"]


def test_an_own_project_s_result_says_it_ran_in_the_workspace(base):
    # Arrange
    tmp_path, images = base
    user, project, root = _own(tmp_path)
    workspace = Workspace([RUNNING], recorded=str(images / NEW))
    # Act
    result = uw.run_for_project(
        user, project, root, ["true"], image=project_image(root), timeout=30,
        runner=Runner(), workspace=workspace.ensure,
    )  # fmt: skip
    # Assert
    assert result["ran_on"] == f"ran in your SciTeX Workspace (job {JOB})"


# --- organisation and collaborator projects: the Hub server, said so --------

HUB = (
    "ran on the Hub server (organisation and shared projects don't have a "
    "SciTeX Workspace yet)"
)


def _org_project(tmp_path: Path):
    user = User.objects.create_user(f"org-{uuid.uuid4().hex[:10]}")
    org = Organization.objects.create(name="Lab", slug=f"lab-{uuid.uuid4().hex[:6]}")
    project = Project.objects.create(name="lab", slug="lab", owner=user, org_owner=org)
    root = tmp_path / "data" / "organizations" / org.slug / "proj" / "lab"
    root.mkdir(parents=True)
    return user, project, root


def _collaborator_project(tmp_path: Path):
    _owner, project, root = _own(tmp_path, None)
    member = User.objects.create_user(f"mem-{uuid.uuid4().hex[:10]}")
    ProjectMembership.objects.create(
        project=project, user=member, permission_level="write"
    )
    return member, project, root


def _hub_run(make, tmp_path, log=None):
    user, project, root = make(tmp_path)
    runner = Runner()
    result = uw.run_for_project(
        user, project, root, ["true"], image=project_image(root), timeout=30,
        log_callback=log, runner=runner,
    )  # fmt: skip
    return result, runner


def test_an_organisation_s_result_says_it_ran_on_the_hub_server(base):
    # Arrange
    tmp_path, _images = base
    # Act
    result, _runner = _hub_run(_org_project, tmp_path)
    # Assert
    assert result["ran_on"] == HUB


def test_a_collaborator_s_result_says_it_ran_on_the_hub_server(base):
    # Arrange
    tmp_path, _images = base
    # Act
    result, _runner = _hub_run(_collaborator_project, tmp_path)
    # Assert
    assert result["ran_on"] == HUB


def test_a_hub_server_run_says_so_in_its_log_first(base):
    # Arrange
    tmp_path, _images = base
    log = []
    # Act
    _hub_run(_org_project, tmp_path, log.append)
    # Assert
    assert log == [f"[{HUB}]"]


def test_a_hub_server_run_is_not_given_a_workspace_job(base):
    # Arrange
    tmp_path, _images = base
    # Act
    _result, runner = _hub_run(_org_project, tmp_path)
    # Assert
    assert runner.events == [("run", None)]


# --- every own-project caller: srun into the Workspace, never a local exec --
# The real runner with the fake SLURM toolkit on PATH: ``apptainer`` is not
# installed here, so a local ``apptainer exec`` would never reach srun.


def _pane_tool_run(base):
    from apps.infra.llm_app.assistant import container_operations as co
    from apps.infra.llm_app.assistant.actions import ActionContext, run_action

    tmp_path, images = base
    user, project, _root = _own(tmp_path)
    ctx = ActionContext(request=None, user=user, project=project, page="/apps/seri/")
    spec = co.ToolSpec("figrecipe_plt_plot", "Plot.", {"type": "object"})
    workspace = Workspace([RUNNING], recorded=str(images / NEW))
    with override_settings(
        SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED=True,
        SCITEX_HUB_ASSISTANT_CONTAINER_GROUPS=(),
        SCITEX_HUB_ASSISTANT_APP_TOOLS={"*": ["*"]},
    ):
        (action,) = co.container_actions(
            ctx, catalogue=[spec],
            container=co.Container(runner=run_in_user_allocation,
                                   workspace=workspace.ensure),
        )  # fmt: skip
        run_action(action, ctx, {})


def _compile_run(base):
    from scitex_writer.workspace_layout import workspace_dir

    from apps.workspace.writer_app.views.editor.api.compilation_full_job import (
        run_compilation_async,
    )

    tmp_path, images = base
    user, project, root = _own(tmp_path)
    workspace_dir(root).mkdir(parents=True)
    workspace = Workspace([RUNNING], recorded=str(images / NEW))
    with override_settings(MEDIA_ROOT=str(tmp_path / "media")):
        run_compilation_async(
            f"job-{uuid.uuid4().hex}", project.id, "manuscript", 30, user.id,
            runner=run_in_user_allocation, workspace=workspace.ensure,
        )  # fmt: skip


def _refresh_run(base):
    from apps.infra.llm_app.assistant import container_catalogue as cat

    tmp_path, images = base
    user, project, root = _own(tmp_path)
    workspace = Workspace([RUNNING], recorded=str(images / NEW))
    try:
        cat.refresh_catalogue(
            user, project, root, runner=run_in_user_allocation,
            workspace=workspace.ensure, timeout=30,
        )  # fmt: skip
    except RuntimeError:
        pass  # the fake srun prints no tool list; only where it ran matters


@pytest.mark.parametrize("caller", [_pane_tool_run, _compile_run, _refresh_run])
def test_an_own_project_caller_runs_through_srun_only(base, fake_slurm, caller):
    # Arrange: the fixtures above
    # Act
    caller(base)
    # Assert
    assert [c["argv"][:2] for c in fake_slurm.calls("srun")] == [
        ["--overlap", f"--jobid={JOB}"]
    ]
