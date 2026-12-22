"""Organisation, collaborator and remote projects run in the OWNER's Workspace.

Operator rulings 2026-12-22: uid 3403 (no stopgaps, no odd fallbacks), uid
3401 (an organisation gets an account with the same mechanism as a user),
uid 3411 1a (the organisation's plan pays), uid 3423 (payment belongs to the
payer). A member's or collaborator's call runs in the owner's SciTeX
Workspace after the Hub's permission check, billed to the owner; anything
else fails visibly and runs nothing.

Real users, organisations, memberships, billing states and folders under
tmp_path; the Workspace is the recording stand-in of ``recording_workspace``
(its start the REAL ``user_workspace._start`` where the spend gate matters),
the runner a recording function, and for the real runner the fake SLURM
toolkit on PATH (``conftest.fake_slurm``). No mocks.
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

from apps.infra.organizations_app.models import Organization, OrganizationMembership
from apps.infra.organizations_app.service_account import service_account_for
from apps.infra.project_app.models import Project, ProjectMembership
from apps.infra.project_app.services.agent_environment import project_image
from apps.infra.spend_app.models import BillingAccountState
from apps.infra.spend_app.services import gate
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

NEW = "sandbox-20261222_090000"


@pytest.fixture
def base(tmp_path):
    """``current-sandbox`` at NEW; no broker reachable (a socket nobody serves)."""
    images = (tmp_path / "singularity").resolve()
    (images / NEW).mkdir(parents=True)
    (images / "current-sandbox").symlink_to(NEW)
    with (
        override_settings(
            BASE_DIR=tmp_path,
            SINGULARITY_IMAGE_PATH=str(images / "current-sandbox"),
            SCITEX_HUB_IMAGE_VERSIONS_DIR="",
            SCITEX_HUB_WORKSPACE_START_TIMEOUT_SECONDS=30,
            SCITEX_HUB_TERMINAL_BROKER_SOCKET=str(tmp_path / "no-broker.sock"),
        ),
        translation.override("en"),
    ):
        yield tmp_path, images


def _name(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _org(tmp_path: Path):
    """An organisation, its project ``lab`` (created by its admin) and member A.

    Member A is an organisation member and the project's write collaborator.
    """
    admin = User.objects.create_user(_name("boss"))
    member = User.objects.create_user(_name("mem"))
    org = Organization.objects.create(name="Lab", slug=_name("lab"))
    OrganizationMembership.objects.create(user=admin, organization=org, role="admin")
    OrganizationMembership.objects.create(user=member, organization=org)
    project = Project.objects.create(name="lab", slug="lab", owner=admin, org_owner=org)
    ProjectMembership.objects.create(
        project=project, user=member, permission_level="write"
    )
    root = tmp_path / "data" / "organizations" / org.slug / "proj" / "lab"
    root.mkdir(parents=True)
    return org, member, project, root


def _shared(tmp_path: Path):
    """A person's project ``lab`` and a write collaborator on it."""
    owner = User.objects.create_user(_name("own"))
    member = User.objects.create_user(_name("col"))
    project = Project.objects.create(name="lab", slug="lab", owner=owner)
    ProjectMembership.objects.create(
        project=project, user=member, permission_level="write"
    )
    root = tmp_path / "data" / "users" / owner.username / "proj" / "lab"
    root.mkdir(parents=True)
    return owner, member, project, root


def _call(caller, project, root, workspace: Workspace, runner=None):
    """``run_for_project`` for *caller*: ``(result, failure, runner)``."""
    runner = runner or Runner(workspace.events)
    try:
        result = uw.run_for_project(
            caller, project, root, ["true"], image=project_image(root), timeout=30,
            runner=runner, workspace=workspace.ensure,
        )  # fmt: skip
    except uw.WorkspaceUnavailable as exc:
        return None, exc, runner
    return result, None, runner


def _running(images) -> Workspace:
    return Workspace([RUNNING], recorded=str(images / NEW))


def _restricted(user) -> None:
    BillingAccountState.objects.create(user=user, state="restricted")


# --- an organisation's project: the organisation's Workspace -----------------


def test_a_member_s_call_runs_in_the_organisation_s_workspace(base):
    # Arrange
    tmp_path, images = base
    org, member, project, root = _org(tmp_path)
    # Act
    _result, _exc, runner = _call(member, project, root, _running(images))
    # Assert
    assert runner.calls[0]["username"] == org.slug


def test_a_stopped_organisation_workspace_is_started_as_the_organisation(base):
    # Arrange
    tmp_path, images = base
    org, member, project, root = _org(tmp_path)
    workspace = Workspace([STOPPED, STARTING, RUNNING], recorded=str(images / NEW))
    # Act
    _call(member, project, root, workspace)
    # Assert
    assert workspace.started == [org.slug]


def test_the_organisation_s_start_line_names_it(base):
    # Arrange
    tmp_path, images = base
    org, member, project, root = _org(tmp_path)
    workspace = Workspace([STOPPED, RUNNING], recorded=str(images / NEW))
    shown = []
    # Act
    uw.run_for_project(
        member, project, root, ["true"], image=project_image(root), timeout=30,
        on_progress=shown.append, runner=Runner(), workspace=workspace.ensure,
    )  # fmt: skip
    # Assert
    assert shown == [f"Starting {org.slug}'s SciTeX Workspace…"]


def test_an_organisation_run_says_where_and_for_whom(base):
    # Arrange
    tmp_path, images = base
    org, member, project, root = _org(tmp_path)
    # Act
    result, _exc, _runner = _call(member, project, root, _running(images))
    # Assert
    assert result["ran_on"] == (
        f"ran in {org.slug}'s SciTeX Workspace for {member.username} (job {JOB})"
    )


def test_the_organisation_s_account_is_created_on_first_need(base):
    # Arrange
    tmp_path, images = base
    org, member, project, root = _org(tmp_path)
    # Act
    _call(member, project, root, _running(images))
    # Assert
    org.refresh_from_db()
    assert org.service_account.username == org.slug


def test_nobody_can_sign_in_as_the_organisation_s_account(base):
    # Arrange
    tmp_path, _images = base
    org, _member, _project, _root = _org(tmp_path)
    # Act
    account = service_account_for(org)
    # Assert
    assert not account.has_usable_password()


def test_the_organisation_s_account_gets_no_gitea_or_linux_account(base):
    # Arrange
    from apps.infra.accounts_app.signals import should_provision_external_accounts

    tmp_path, _images = base
    org, _member, _project, _root = _org(tmp_path)
    account = service_account_for(org)
    # Act
    provision = should_provision_external_accounts(account.profile)
    # Assert
    assert provision is False


def test_a_person_holding_the_organisation_s_name_stops_its_account(base):
    # Arrange
    tmp_path, images = base
    org, member, project, root = _org(tmp_path)
    User.objects.create_user(org.slug)
    # Act
    _result, exc, _runner = _call(member, project, root, _running(images))
    # Assert
    assert exc.reason == (
        f"{org.slug} cannot have its own account: the name {org.slug} belongs to "
        "a person's account."
    )


def test_the_organisation_s_workspace_is_billed_to_the_organisation(base):
    # Arrange
    from apps.workspace.console_app.services.workload_sessions import (
        resolve_terminal_owner,
    )

    tmp_path, _images = base
    org, _member, project, _root = _org(tmp_path)
    account = service_account_for(org)
    # Act
    payer, _project_id = resolve_terminal_owner(org.slug, project.slug)
    # Assert
    assert payer == account.pk


def test_the_organisation_s_workspace_mounts_the_organisation_s_home(base):
    # Arrange
    from apps.infra.workspace_app.services.environment import workspace_homes

    tmp_path, _images = base
    org, _member, project, _root = _org(tmp_path)
    account = service_account_for(org)
    # Act
    home, _on_nodes = workspace_homes(account, project)
    # Assert
    assert home == tmp_path / "data" / "organizations" / org.slug


def test_the_organisation_s_project_is_at_its_home_in_the_container(base):
    # Arrange
    from apps.infra.llm_app.assistant.actions import ActionContext
    from apps.infra.llm_app.assistant.container_run import container_project_dirs

    tmp_path, _images = base
    org, member, project, root = _org(tmp_path)
    ctx = ActionContext(request=None, user=member, project=project)
    # Act
    dirs = container_project_dirs(ctx, root)
    # Assert
    assert dirs == [f"/home/{org.slug}/proj/lab"]


# --- the permission check ------------------------------------------------------


def test_a_non_member_is_refused_by_the_permission_check(base):
    # Arrange
    tmp_path, images = base
    _org_, _member, project, root = _org(tmp_path)
    stranger = User.objects.create_user(_name("out"))
    # Act
    _result, exc, _runner = _call(stranger, project, root, _running(images))
    # Assert
    assert exc.reason == (
        "You are not a member of lab, so its tools can't run for you."
    )


def test_a_refused_non_member_starts_and_runs_nothing(base):
    # Arrange
    tmp_path, images = base
    _org_, _member, project, root = _org(tmp_path)
    stranger = User.objects.create_user(_name("out"))
    workspace = Workspace([STOPPED, RUNNING], recorded=str(images / NEW))
    # Act
    _call(stranger, project, root, workspace)
    # Assert
    assert workspace.events == []


def test_an_organisation_member_not_on_the_project_is_refused(base):
    # Arrange
    tmp_path, images = base
    org, _member, project, root = _org(tmp_path)
    other = User.objects.create_user(_name("mem"))
    OrganizationMembership.objects.create(user=other, organization=org)
    # Act
    _result, exc, _runner = _call(other, project, root, _running(images))
    # Assert
    assert exc is not None


# --- billing: the organisation's plan, never the member -----------------------


def _org_without_credit(base):
    tmp_path, _images = base
    org, member, project, root = _org(tmp_path)
    _restricted(service_account_for(org))
    workspace = Workspace([STOPPED])
    workspace.start_with = uw._start  # the real start: the spend gate first
    return org, member, project, root, workspace


def test_an_organisation_without_credit_fails_visibly(base):
    # Arrange
    org, member, project, root, workspace = _org_without_credit(base)
    # Act
    _result, exc, _runner = _call(member, project, root, workspace)
    # Assert
    assert exc.reason == (
        f"{org.slug}'s plan cannot pay for this run: its account is restricted "
        "because a payment did not go through."
    )


def test_the_fix_names_the_organisation_s_administrators(base):
    # Arrange
    org, member, project, root, workspace = _org_without_credit(base)
    admin = org.memberships.get(role="admin").user.username
    # Act
    _result, exc, _runner = _call(member, project, root, workspace)
    # Assert
    assert exc.fix == (
        f"An administrator of {org.slug} ({admin}) can add credit or raise its "
        "spend cap; the run is never charged to you."
    )


def test_the_fix_links_the_organisation_s_billing_page(base):
    # Arrange
    org, member, project, root, workspace = _org_without_credit(base)
    # Act
    _result, exc, _runner = _call(member, project, root, workspace)
    # Assert
    assert exc.url == f"/{org.slug}/settings/billing/"


def test_an_organisation_without_credit_runs_nothing(base):
    # Arrange
    _org_, member, project, root, workspace = _org_without_credit(base)
    # Act
    _result, _exc, runner = _call(member, project, root, workspace)
    # Assert
    assert runner.calls == []


def test_a_member_without_credit_is_not_the_payer(base):
    # Arrange: the member is restricted, the organisation is not
    tmp_path, _images = base
    _org_, member, project, root = _org(tmp_path)
    _restricted(member)
    workspace = Workspace([STOPPED])
    workspace.start_with = uw._start
    # Act: the start passes the gate and reaches the (absent) broker
    _result, exc, _runner = _call(member, project, root, workspace)
    # Assert
    assert not isinstance(exc.__cause__, gate.Refused)


# --- a collaborator on a person's project: the owner's Workspace --------------


def test_a_collaborator_s_call_runs_in_the_owner_s_workspace(base):
    # Arrange
    tmp_path, images = base
    owner, member, project, root = _shared(tmp_path)
    # Act
    _result, _exc, runner = _call(member, project, root, _running(images))
    # Assert
    assert runner.calls[0]["username"] == owner.username


def test_a_collaborator_s_call_starts_the_owner_s_workspace(base):
    # Arrange
    tmp_path, images = base
    owner, member, project, root = _shared(tmp_path)
    workspace = Workspace([STOPPED, RUNNING], recorded=str(images / NEW))
    # Act
    _call(member, project, root, workspace)
    # Assert
    assert workspace.started == [owner.username]


def test_a_collaborator_s_run_says_whose_workspace_and_for_whom(base):
    # Arrange
    tmp_path, images = base
    owner, member, project, root = _shared(tmp_path)
    # Act
    result, _exc, _runner = _call(member, project, root, _running(images))
    # Assert
    assert result["ran_on"] == (
        f"ran in {owner.username}'s SciTeX Workspace for {member.username} (job {JOB})"
    )


def test_an_owner_without_credit_fails_visibly_naming_the_owner(base):
    # Arrange
    tmp_path, _images = base
    owner, member, project, root = _shared(tmp_path)
    _restricted(owner)
    workspace = Workspace([STOPPED])
    workspace.start_with = uw._start
    # Act
    _result, exc, _runner = _call(member, project, root, workspace)
    # Assert
    assert exc.fix == (
        f"{owner.username}, the project's owner, can add credit or raise their "
        "spend cap; the run is never charged to you."
    )


def test_an_owner_without_credit_runs_nothing_for_the_collaborator(base):
    # Arrange
    tmp_path, _images = base
    owner, member, project, root = _shared(tmp_path)
    _restricted(owner)
    workspace = Workspace([STOPPED])
    workspace.start_with = uw._start
    # Act
    _result, _exc, runner = _call(member, project, root, workspace)
    # Assert
    assert runner.calls == []


def test_an_expired_collaborator_is_refused(base):
    # Arrange
    from datetime import timedelta

    from django.utils import timezone

    tmp_path, images = base
    _owner, member, project, root = _shared(tmp_path)
    ProjectMembership.objects.filter(project=project, user=member).update(
        expires_at=timezone.now() - timedelta(days=1)
    )
    # Act
    _result, exc, _runner = _call(member, project, root, _running(images))
    # Assert
    assert exc is not None


# --- a remote (SSHFS) project -------------------------------------------------


def test_a_remote_project_without_a_mount_in_the_workspace_fails_visibly(base):
    # Arrange
    tmp_path, images = base
    owner = User.objects.create_user(_name("rem"))
    project = Project.objects.create(
        name="far", slug="far", owner=owner, project_type="remote"
    )
    mount = tmp_path / "scitex_remote" / str(owner.pk) / "far"
    mount.mkdir(parents=True)
    # Act
    _result, exc, _runner = _call(owner, project, mount, _running(images))
    # Assert
    assert exc.reason == (
        "Remote projects can't run tools yet: their folder is mounted on the "
        "Hub only, not in a SciTeX Workspace."
    )


def test_a_remote_project_runs_nothing(base):
    # Arrange
    tmp_path, images = base
    owner = User.objects.create_user(_name("rem"))
    project = Project.objects.create(
        name="far", slug="far", owner=owner, project_type="remote"
    )
    mount = tmp_path / "scitex_remote" / str(owner.pk) / "far"
    mount.mkdir(parents=True)
    workspace = _running(images)
    # Act
    _result, _exc, runner = _call(owner, project, mount, workspace)
    # Assert
    assert runner.calls == []


# --- Japanese ------------------------------------------------------------------


@pytest.fixture
def compiled_catalogs():
    """``locale/**/*.po`` compiled to ``.mo`` (gitignored), as the i18n tests do."""
    script = Path(__file__).resolve().parents[4] / "scripts/i18n/compile_catalogs.py"
    subprocess.run([sys.executable, str(script)], cwd=script.parents[2], check=True)
    translation.trans_real._translations.clear()
    yield
    translation.trans_real._translations.clear()


def test_the_organisation_s_start_line_is_japanese(compiled_catalogs):
    # Arrange
    from apps.workspace.console_app.services.workspace_owner import (
        Owner,
        starting_label,
    )

    owner = Owner(account=User(username="lab"), organization=Organization(slug="lab"))
    # Act
    with translation.override("ja"):
        label = starting_label(owner, User(username="ana"))
    # Assert
    assert label == "lab の SciTeX Workspace（作業環境）を起動中…"


# --- no project kind reaches a local apptainer exec ---------------------------
# The real runner with the fake SLURM toolkit on PATH: ``apptainer`` is not
# installed here, so a local ``apptainer exec`` would never reach srun.


def _pane_tool_run(caller, project, workspace):
    from apps.infra.llm_app.assistant import container_operations as co
    from apps.infra.llm_app.assistant.actions import ActionContext, run_action

    ctx = ActionContext(request=None, user=caller, project=project, page="/apps/seri/")
    spec = co.ToolSpec("figrecipe_plt_plot", "Plot.", {"type": "object"})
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


def _compile_run(caller, project, workspace):
    from scitex_writer.workspace_layout import workspace_dir

    from apps.infra.project_app.services.file_changes import project_root
    from apps.workspace.writer_app.views.editor.api.compilation_full_job import (
        run_compilation_async,
    )

    workspace_dir(project_root(project)).mkdir(parents=True)
    run_compilation_async(
        f"job-{uuid.uuid4().hex}", project.id, "manuscript", 30, caller.id,
        runner=run_in_user_allocation, workspace=workspace.ensure,
    )  # fmt: skip


def _refresh_run(caller, project, workspace):
    from apps.infra.llm_app.assistant import container_catalogue as cat
    from apps.infra.project_app.services.file_changes import project_root

    try:
        cat.refresh_catalogue(
            caller, project, project_root(project), runner=run_in_user_allocation,
            workspace=workspace.ensure, timeout=30,
        )  # fmt: skip
    except RuntimeError:
        pass  # the fake srun prints no tool list; only where it ran matters


def _org_caller(tmp_path):
    org, member, project, _root = _org(tmp_path)
    return member, project, org.slug


def _shared_caller(tmp_path):
    owner, member, project, _root = _shared(tmp_path)
    return member, project, owner.username


@pytest.mark.parametrize("caller", [_pane_tool_run, _compile_run, _refresh_run])
@pytest.mark.parametrize("kind", [_org_caller, _shared_caller])
def test_every_caller_runs_through_srun_into_the_owner_s_workspace(
    base, fake_slurm, caller, kind
):
    # Arrange
    tmp_path, images = base
    member, project, owner = kind(tmp_path)
    # Act
    with override_settings(MEDIA_ROOT=str(tmp_path / "media")):
        caller(member, project, _running(images))
    # Assert
    assert [c["argv"][:7] for c in fake_slurm.calls("srun")] == [
        ["--overlap", f"--jobid={JOB}", "apptainer", "exec",
         "--env", "PYTHONPYCACHEPREFIX=/scratch/.pycache",
         f"instance://scitex-{owner}"]
    ]  # fmt: skip


def test_the_runner_refuses_to_run_without_a_workspace_job(base):
    # Arrange
    tmp_path, _images = base
    # Act
    try:
        run_in_user_allocation("ana", ["true"], tmp_path, job_id="")
        refusal = ""
    except ValueError as exc:
        refusal = str(exc)
    # Assert
    assert "only in its owner's Workspace" in refusal
