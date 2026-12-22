"""The Workspace starts on its project's image, and the broker checks it.

The real broker over its own socket, the real ``environment`` service, real
image files under tmp_path and the fake SLURM toolkit on PATH. No mocks.
"""

from __future__ import annotations

import socket
import time
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from apps.infra.project_app.models import Project
from apps.infra.project_app.services.agent_environment import record_environment
from apps.infra.workspace_app.services import environment
from apps.workspace.console_app.models import WorkloadSession
from apps.workspace.console_app.services.apptainer_runner import ALLOCATION_IMAGE_TAG
from apps.workspace.console_app.services.terminal_broker._handlers_shared import (
    ensure_allocation,
)
from apps.workspace.console_app.services.terminal_broker._running_programs import (
    END,
    START,
)
from apps.workspace.console_app.services.terminal_broker.session import SessionState
from apps.workspace.console_app.services.terminal_broker.shell import Shell
from tests.apps.console_app.services.conftest import fake_slurm  # noqa: F401
from tests.apps.workspace_app.test_environment_lifecycle import (  # noqa: F401
    _user,
    served,
    shared_mode,
)

# The broker answers from its own threads: they must see the rows.
pytestmark = pytest.mark.django_db(transaction=True)

OLD = "sac-scitex-2026-1025-090159"
NEW = "sac-scitex-2026-1222-064419"
NODES = "/node/images"
JOB = "6161"


@pytest.fixture
def images(tmp_path, settings):
    root = (tmp_path / "images").resolve()
    root.mkdir()
    for name in (OLD, NEW):
        (root / f"{name}.sif").write_bytes(b"SIF")
    (root / "current-sandbox").symlink_to(f"{NEW}.sif")
    settings.BASE_DIR = tmp_path
    settings.USER_DATA_ROOT = str(tmp_path / "data" / "users")
    settings.SINGULARITY_IMAGE_PATH = str(root / "current-sandbox")
    settings.SCITEX_HUB_IMAGE_VERSIONS_DIR = ""
    settings.SCITEX_HUB_SLURM_IMAGE_VERSIONS_DIR = NODES
    return root


def _project(tmp_path: Path, version: str) -> tuple[User, Project]:
    user = _user("img")
    project = Project.objects.create(name="lab", slug="lab", owner=user)
    root = tmp_path / "data" / "users" / user.username / "proj" / "lab"
    root.mkdir(parents=True, exist_ok=True)
    record_environment(root, image={"image": "x", "version": version})
    return user, project


# --- the start ---------------------------------------------------------------


def _start_refusal(user, project) -> str:
    try:
        environment.start_message(user, project)
    except environment.EnvironmentUnavailable as exc:
        return exc.user_message
    return ""


def test_the_start_names_the_project_s_image_as_the_node_sees_it(images, tmp_path):
    # Arrange
    user, project = _project(tmp_path, OLD)
    # Act
    message = environment.start_message(user, project)
    # Assert
    assert message["container_path"] == f"{NODES}/{OLD}.sif"


def test_a_start_whose_version_is_gone_is_refused(images, tmp_path):
    # Arrange
    user, project = _project(tmp_path, "sac-scitex-gone")
    # Act
    said = _start_refusal(user, project)
    # Assert
    assert "sac-scitex-gone is no longer kept" in said


def _start(broker, user, project, **changed):
    message = {**environment.start_message(user, project), **changed}
    return ensure_allocation(broker, {"username": user.username, **message}, None)


def test_the_broker_refuses_a_path_that_is_no_offered_image(
    images,
    tmp_path,
    served,  # noqa: F811
    fake_slurm,  # noqa: F811
):
    # Arrange
    user, project = _project(tmp_path, OLD)
    # Act
    _start(served.broker, user, project, container_path="/tmp/evil.sif")
    # Assert
    assert fake_slurm.calls("sbatch") == []


def test_the_started_workspace_records_the_project_s_image(
    images,
    tmp_path,
    served,  # noqa: F811
    fake_slurm,  # noqa: F811
):
    # Arrange
    user, project = _project(tmp_path, OLD)
    fake_slurm.set(FAKE_SRUN_STDOUT=f"scitex-{user.username}")
    # Act
    _start(served.broker, user, project)
    # Assert
    row = WorkloadSession.objects.get(user=user)
    assert row.tags[ALLOCATION_IMAGE_TAG] == str(images / f"{OLD}.sif")


# --- a restart on another image ----------------------------------------------


class _Running:
    """A user's Workspace on NEW, started an hour ago and unused since; the
    user's project needs OLD."""

    def __init__(self, served, images, tmp_path):  # noqa: F811
        self.user, self.project = _project(tmp_path, OLD)
        self.broker = served.broker
        self.row = WorkloadSession.objects.create(
            user=self.user, workload=WorkloadSession.WORKLOAD_TERMINAL,
            scheduler_job_id=JOB, host="h",
            started_at=timezone.now() - timedelta(hours=1),
            tags={ALLOCATION_IMAGE_TAG: str(images / f"{NEW}.sif")},
        )  # fmt: skip
        self.alloc = served.run_environment_for(
            self.user.username, started_at=time.time() - 3600
        )
        self.alloc.job_id = JOB

    def open_terminal(self, *, client=None, idle_seconds: float = 3600) -> Shell:
        shell = Shell(
            shell_id="s1", allocation_id=self.alloc.allocation_id,
            username=self.user.username, screen_session="scitex-0", command=["true"],
        )  # fmt: skip
        shell.state = SessionState.RUNNING
        shell.client_socket = client
        shell.last_activity = time.time() - idle_seconds
        self.broker.shells["s1"] = shell
        return shell

    def lists(self, *processes: str) -> None:
        """What the job step that lists the instance's processes prints."""
        init = "1 (appinit) S 0 1\tappinit\x01"
        self.slurm.set(FAKE_SRUN_STDOUT="\n".join([START, init, *processes, END]))

    def restart(self) -> dict:
        return environment.restart(self.user, self.project)

    @property
    def still_there(self) -> bool:
        return (
            self.broker.alloc_index.get((self.user.username,))
            == self.alloc.allocation_id
        )


def _wait_for_threads(seconds: float = 30.0) -> None:
    """The broker's start and stop threads end before the database is flushed."""
    import threading

    deadline = time.time() + seconds
    while time.time() < deadline and any(
        t.name in ("env-start", "stop") for t in threading.enumerate()
    ):
        time.sleep(0.1)


@pytest.fixture
def running(served, images, tmp_path, shared_mode, fake_slurm):  # noqa: F811
    fake_slurm.set(FAKE_SQUEUE_STATE="GONE")
    workspace = _Running(served, images, tmp_path)
    workspace.slurm = fake_slurm
    workspace.lists()
    yield workspace
    served.broker.shells.clear()
    environment.stop(workspace.user)
    _wait_for_threads()


def test_a_connected_terminal_keeps_the_workspace(running):
    # Arrange
    page, broker_end = socket.socketpair()
    running.open_terminal(client=broker_end)
    # Act
    answer = running.restart()
    page.close(), broker_end.close()
    # Assert
    assert (answer.get("busy"), running.still_there) == ("terminal", True)


def test_a_terminal_used_minutes_ago_keeps_the_workspace(running):
    # Arrange
    running.open_terminal(idle_seconds=120)
    # Act
    answer = running.restart()
    # Assert
    assert (answer.get("busy"), running.still_there) == ("terminal", True)


def test_a_shell_left_at_its_prompt_does_not_keep_the_workspace(running):
    # Arrange
    running.open_terminal()
    running.lists("20 (bash) S 0 20\t/bin/bash\x01-l\x01")
    # Act
    running.restart()
    # Assert
    assert not running.still_there


def test_a_program_left_running_keeps_the_workspace_and_is_named(running):
    # Arrange
    running.open_terminal()
    running.lists("30 (python3) S 20 30\tpython3\x01fit.py\x01")
    # Act
    answer = running.restart()
    # Assert
    assert (answer.get("busy"), answer.get("programs"), running.still_there) == (
        "program",
        ["python3"],
        True,
    )


def test_a_workspace_whose_programs_cannot_be_read_is_kept(running):
    # Arrange
    running.slurm.set(FAKE_SRUN_STDOUT="srun: error: step creation disabled")
    # Act
    answer = running.restart()
    # Assert
    assert (answer.get("busy"), running.still_there) == ("unchecked", True)


def test_a_page_that_left_is_no_longer_connected(running):
    # Arrange
    page, broker_end = socket.socketpair()
    shell = running.open_terminal(client=broker_end)
    # Act
    running.broker._detach(shell, broker_end)
    page.close(), broker_end.close()
    # Assert
    assert shell.client_socket is None


def test_a_page_that_left_keeps_the_one_that_took_over(running):
    # Arrange
    old, new = socket.socketpair()
    shell = running.open_terminal(client=new)
    # Act
    running.broker._detach(shell, old)
    kept = shell.client_socket is new
    old.close(), new.close()
    # Assert
    assert kept


def test_a_run_in_progress_keeps_the_workspace(running):
    # Arrange
    WorkloadSession.objects.filter(pk=running.row.pk).update(
        tool_active_at=timezone.now()
    )
    # Act
    answer = running.restart()
    # Assert
    assert (answer.get("busy"), running.still_there) == ("run", True)


def test_a_workspace_just_started_is_kept_for_who_started_it(running):
    # Arrange
    running.alloc.started_at = time.time()
    # Act
    answer = running.restart()
    # Assert
    assert (answer.get("busy"), running.still_there) == ("run", True)


def test_a_terminal_being_opened_keeps_the_workspace(running):
    # Arrange: its shell is not registered until srun has answered
    running.alloc.attached_at = time.time()
    # Act
    answer = running.restart()
    # Assert
    assert (answer.get("busy"), running.still_there) == ("run", True)


def test_a_queued_job_keeps_the_workspace(running):
    # Arrange
    WorkloadSession.objects.create(
        user=running.user, workload=WorkloadSession.WORKLOAD_JOB,
        scheduler_job_id="77", host="h",
    )  # fmt: skip
    # Act
    answer = running.restart()
    # Assert
    assert (answer.get("busy"), running.still_there) == ("job", True)


def test_a_refused_image_keeps_the_workspace(running):
    # Arrange
    message = environment.start_message(running.user, running.project)
    message["container_path"] = "/tmp/evil.sif"
    # Act
    try:
        environment._ask("env_restart", running.user.username, **message)
    except environment.EnvironmentUnavailable:
        pass
    # Assert
    assert running.still_there


def test_an_unused_workspace_is_replaced(running):
    # Arrange
    before = running.still_there
    # Act
    running.restart()
    # Assert
    assert (before, running.still_there) == (True, False)


# --- the ID on the page ------------------------------------------------------


def test_the_status_names_the_image_the_workspace_runs(running):
    # Arrange
    user = running.user
    # Act
    state = environment.status(user)
    # Assert
    assert state["image_id"] == NEW


def test_the_workspace_page_shows_the_image_id(running, client):
    # Arrange
    client.force_login(running.user)
    # Act
    page = client.get("/apps/workspace/dashboard/").content.decode()
    # Assert
    assert NEW in page
