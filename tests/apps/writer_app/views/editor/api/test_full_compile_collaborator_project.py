"""A full compile runs in the PROJECT's folder, whoever starts it.

WHY THIS TEST EXISTS. ``compile_full_view`` admits anyone who may edit the
project (owner, or a write/admin member). The job then looked for the
project under the REQUESTING user's folder, so a collaborator got "Project
directory not found", or compiled their OWN project that shares the slug.
And it attached to the requester's allocation, whose instance mounts only
their home, where the owner's project is absent.

And an owner attached to a live allocation had the engine pointed at
``/workspace/...``, where only the Hub server's ``apptainer exec`` binds the
project; the allocation's instance has it at ``/home/<user>/proj/<slug>``.
Since the operator's rulings of 2026-12-22 (no fallbacks; an organisation
gets its own account) every compile runs ONLY in the SciTeX Workspace of the
project's OWNER: the owner's own, also for a collaborator; an
organisation's, run by its service account, for its projects. The log says
where and for whom.

Real users, projects and folders; the runner is a plain recording function
with ``run_in_user_allocation``'s signature that resolves the command as the
runner does, for the job it is given, and the Workspace a recording one
(``recording_workspace``) running the shared image.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from scitex_writer.workspace_layout import workspace_dir

from apps.infra.organizations_app.models import Organization
from apps.infra.project_app.models import Project, ProjectMembership
from apps.workspace.console_app.services.apptainer_runner import resolve_inner_cmd
from apps.workspace.writer_app.views.editor.api.compilation_full_job import (
    COMPILATION_JOBS,
    _resolve_project_dir,
    run_compilation_async,
)
from tests.apps.console_app.services.recording_workspace import (
    JOB,
    RUNNING,
    Workspace,
)

pytestmark = pytest.mark.django_db
User = get_user_model()


class Recorder:
    """A runner: records each call, answers with a failed compile.

    The command is resolved for the job it is given, as in
    ``run_in_user_allocation``.
    """

    def __init__(self):
        self.calls = []

    def __call__(
        self,
        username,
        inner_cmd,
        project_dir,
        timeout=300,
        log_callback=None,
        *,
        job_id,
        container_path=None,
    ):
        argv = resolve_inner_cmd(username, inner_cmd, project_dir)
        self.calls.append(
            {"username": username, "inner_cmd": argv,
             "project_dir": project_dir, "job_id": job_id,
             "container_path": container_path}
        )  # fmt: skip
        return {"success": False, "returncode": 1, "stdout": "", "stderr": ""}


def _workspace() -> Workspace:
    """The user's SciTeX Workspace, running the shared image."""
    from apps.infra.project_app.services.agent_environment import (
        configured_image_path,
    )

    return Workspace([RUNNING], recorded=str(configured_image_path()))


@pytest.fixture
def base(tmp_path):
    with override_settings(BASE_DIR=tmp_path, MEDIA_ROOT=str(tmp_path / "media")):
        yield tmp_path


def _user():
    return User.objects.create_user(f"compile-{uuid.uuid4().hex[:10]}")


def _own_project(base: Path, user, slug: str = "paper"):
    """``user``'s project ``slug`` with a Writer workspace in its folder."""
    project = Project.objects.create(name=slug, slug=slug, owner=user)
    root = base / "data" / "users" / user.username / "proj" / slug
    workspace_dir(root).mkdir(parents=True)
    return project, root


def _shared_project(base: Path):
    """The owner's ``paper``, a write member, and the member's own ``paper``."""
    project, root = _own_project(base, _user())
    member = _user()
    ProjectMembership.objects.create(
        project=project, user=member, permission_level="write"
    )
    _own_project(base, member)
    return project, root, member


def _compile(project, user, recorder=None) -> dict:
    recorder = recorder or Recorder()
    run_compilation_async(
        f"job-{uuid.uuid4().hex}", project.id, "manuscript", 60, user.id,
        runner=recorder, workspace=_workspace().ensure,
    )  # fmt: skip
    return recorder.calls[0]


def _log(project, user) -> list:
    """The compile job's log lines."""
    job_id = f"job-{uuid.uuid4().hex}"
    COMPILATION_JOBS[job_id] = {"status": "queued", "log": [], "result": None}
    run_compilation_async(
        job_id, project.id, "manuscript", 60, user.id, runner=Recorder(),
        workspace=_workspace().ensure,
    )  # fmt: skip
    return COMPILATION_JOBS.pop(job_id)["log"]


def _container_workspace_of(root: Path, container_root: str) -> str:
    return f"{container_root}/{workspace_dir(root).relative_to(root).as_posix()}"


def test_an_owner_s_project_resolves_to_the_owner_s_folder(base):
    # Arrange
    project, root = _own_project(base, _user())
    # Act
    resolved = _resolve_project_dir(project)
    # Assert
    assert resolved == root


def test_an_owner_s_compile_runs_in_the_owner_s_folder(base):
    # Arrange
    owner = _user()
    project, root = _own_project(base, owner)
    # Act
    call = _compile(project, owner)
    # Assert
    assert call["project_dir"] == root


def test_an_owner_s_compile_runs_in_their_workspace(base):
    # Arrange
    owner = _user()
    project, _root = _own_project(base, owner)
    # Act
    call = _compile(project, owner)
    # Assert
    assert call["job_id"] == JOB


def test_an_owner_with_a_job_points_the_engine_at_their_home(base):
    # Arrange
    owner = _user()
    project, root = _own_project(base, owner)
    expected = _container_workspace_of(root, f"/home/{owner.username}/proj/paper")
    # Act
    call = _compile(project, owner)
    # Assert
    assert call["inner_cmd"][5] == expected


def test_a_collaborator_s_compile_runs_in_the_owner_s_folder(base):
    # Arrange: the member also has a project of the same slug.
    project, owner_root, member = _shared_project(base)
    # Act
    call = _compile(project, member)
    # Assert
    assert call["project_dir"] == owner_root


def test_a_collaborator_s_compile_runs_in_the_owner_s_workspace(base):
    # Arrange
    project, _root, member = _shared_project(base)
    # Act
    call = _compile(project, member)
    # Assert
    assert (call["username"], call["job_id"]) == (project.owner.username, JOB)


def test_a_collaborator_s_compile_log_says_whose_workspace_and_for_whom(base):
    # Arrange
    project, _root, member = _shared_project(base)
    # Act
    log = _log(project, member)
    # Assert
    assert (
        f"Ran: ran in {project.owner.username}'s SciTeX Workspace for "
        f"{member.username} (job {JOB})"
    ) in log


def test_a_collaborator_s_compile_points_the_engine_at_the_owner_s_home(base):
    # Arrange
    project, owner_root, member = _shared_project(base)
    expected = _container_workspace_of(
        owner_root, f"/home/{project.owner.username}/proj/paper"
    )
    # Act
    call = _compile(project, member)
    # Assert
    assert call["inner_cmd"][5] == expected


def _org_project(base: Path):
    """``paper`` of an organisation, owned by the requester, with a workspace.

    Its folder is ``data/organizations/<org>/proj/paper``: the organisation's
    home, which its own Workspace mounts at ``/home/<org>``.
    """
    owner = _user()
    org = Organization.objects.create(
        name=f"Lab {owner.username}", slug=f"lab-{owner.username}"
    )
    project = Project.objects.create(
        name="paper", slug="paper", owner=owner, org_owner=org
    )
    root = base / "data" / "organizations" / org.slug / "proj" / "paper"
    workspace_dir(root).mkdir(parents=True)
    return project, root, owner


def test_an_organisation_s_compile_runs_in_the_organisation_s_folder(base):
    # Arrange
    project, root, owner = _org_project(base)
    # Act
    call = _compile(project, owner)
    # Assert
    assert call["project_dir"] == root


def test_an_organisation_s_compile_runs_in_the_organisation_s_workspace(base):
    # Arrange
    project, _root, owner = _org_project(base)
    # Act
    call = _compile(project, owner)
    # Assert
    assert (call["username"], call["job_id"]) == (project.org_owner.slug, JOB)


def test_an_organisation_s_compile_log_says_whose_workspace_and_for_whom(base):
    # Arrange
    project, _root, owner = _org_project(base)
    # Act
    log = _log(project, owner)
    # Assert
    assert (
        f"Ran: ran in {project.org_owner.slug}'s SciTeX Workspace for "
        f"{owner.username} (job {JOB})"
    ) in log


def test_an_organisation_s_compile_points_the_engine_at_its_home(base):
    # Arrange
    project, root, owner = _org_project(base)
    expected = _container_workspace_of(
        root, f"/home/{project.org_owner.slug}/proj/paper"
    )
    # Act
    call = _compile(project, owner)
    # Assert
    assert call["inner_cmd"][5] == expected
