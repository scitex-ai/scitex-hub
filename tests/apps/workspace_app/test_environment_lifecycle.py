"""The Workspace page manages the signed-in user's computing environment.

Real URLconf through the Django test client, real ``TerminalBroker`` message
handling over a real Unix socket (the broker's own wire protocol), real
``Allocation`` and ``IdleReaper`` objects. SLURM is not installed where this
runs, so a start fails exactly as it does on a server without compute: that
path is asserted, and a running environment is an ``Allocation`` put into the
broker the way ``ensure_allocation`` leaves it. No mocks.
"""

from __future__ import annotations

import json
import os
import socket
import threading
import time
from pathlib import Path
from uuid import uuid4

import pytest
from django.contrib.auth.models import User

from apps.workspace.console_app.services.terminal_broker.allocation import (
    Allocation,
    AllocationState,
)
from apps.workspace.console_app.services.terminal_broker.broker import TerminalBroker
from apps.workspace.console_app.services.terminal_broker.idle_reaper import IdleReaper
from tests.apps.console_app.services.conftest import fake_slurm  # noqa: F401

pytestmark = pytest.mark.django_db

STATUS = "/apps/workspace/api/status/"
FLAG = "SCITEX_HUB_SLURM_SHARED_ALLOCATION"
INTERNALS = ("/app/", "/home/", "docker", "sbatch", "squeue", "sinfo", "slurm", ".sif")


class _Served:
    """A real broker answering on a temporary socket (accept loop only)."""

    def __init__(self, path: str):
        self.broker = TerminalBroker(socket_path=path)
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(path)
        self.sock.listen(16)
        self.running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while self.running:
            try:
                client, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(
                target=self.broker._handle_client, args=(client,), daemon=True
            ).start()

    def close(self):
        self.running = False
        self.sock.close()

    def run_environment_for(self, username: str, *, started_at: float) -> Allocation:
        alloc = Allocation(
            username=username,
            project_slug="p",
            container_path="unused.sif",
            host_user_dir=Path("unused"),
            host_project_dir=Path("unused"),
        )
        alloc.state = AllocationState.READY
        alloc.started_at = started_at
        with self.broker.lock:
            self.broker.allocations[alloc.allocation_id] = alloc
            self.broker.alloc_index[(username,)] = alloc.allocation_id
        return alloc

    def holds(self, username: str) -> bool:
        with self.broker.lock:
            return (username,) in self.broker.alloc_index


@pytest.fixture
def served(settings):
    # AF_UNIX paths are limited to ~100 bytes; pytest's tmp_path can exceed it.
    path = f"/tmp/stx-env-{uuid4().hex[:12]}.sock"
    settings.SCITEX_HUB_TERMINAL_BROKER_SOCKET = path
    srv = _Served(path)
    yield srv
    srv.close()
    Path(path).unlink(missing_ok=True)


def _with_flag(value):
    old = os.environ.pop(FLAG, None)
    if value is not None:
        os.environ[FLAG] = value
    return old


@pytest.fixture
def shared_mode():
    """The production mode: one allocation per user, shells attach to it."""
    old = _with_flag("true")
    yield
    _with_flag(old)


@pytest.fixture
def per_tab_mode():
    old = _with_flag(None)
    yield
    _with_flag(old)


def _user(prefix="ws"):
    return User.objects.create_user(username=f"{prefix}-{uuid4().hex[:10]}")


@pytest.fixture
def alice(client):
    user = _user("alice")
    client.force_login(user)
    return user


# -- status ------------------------------------------------------------------


def test_status_of_a_fresh_account_is_stopped(client, alice, served):
    # Arrange: the fixtures above
    # Act
    body = client.get(STATUS).json()
    # Assert
    assert body["status"] == "stopped"


def test_status_reports_the_idle_limit(client, alice, served, settings):
    # Arrange: the fixtures above
    # Act
    body = client.get(STATUS).json()
    # Assert
    assert body["idle_stop_minutes"] == settings.SPEND_CONTROLS["idle_stop_minutes"]


def test_status_of_a_running_environment(client, alice, served):
    # Arrange
    served.run_environment_for(alice.username, started_at=time.time() - 5)
    # Act
    body = client.get(STATUS).json()
    # Assert
    assert body["status"] == "running"


def test_status_counts_idle_seconds_from_the_start(client, alice, served):
    # Arrange
    served.run_environment_for(alice.username, started_at=time.time() - 120)
    # Act
    body = client.get(STATUS).json()
    # Assert
    assert body["idle_seconds"] >= 120


def test_status_counts_idle_seconds_from_the_last_tool_run(
    client, alice, served, fake_slurm, tmp_path
):
    # Arrange: started two minutes ago; the Hub just ran a tool in it.
    from apps.workspace.console_app.models import WorkloadSession
    from apps.workspace.console_app.services.apptainer_runner import (
        run_in_user_allocation,
    )

    served.run_environment_for(alice.username, started_at=time.time() - 120)
    WorkloadSession.objects.create(
        user=alice, workload="terminal", scheduler_job_id="4242", host="h"
    )
    run_in_user_allocation(alice.username, ["true"], tmp_path, job_id="4242")
    # Act
    body = client.get(STATUS).json()
    # Assert
    assert body["idle_seconds"] < 60


# -- resuming: a start waiting for the previous session to be released -------


@pytest.fixture
def resuming(alice, served):
    """The broker's own record of a start that waits for the previous
    session (what ``ensure_allocation``'s ``on_wait`` sets)."""
    from apps.workspace.console_app.services.terminal_broker import _environment

    entry = {"since": time.time(), "error": "", "done": False, "phase": "resuming"}
    with _environment._starts_lock:
        _environment._starts[alice.username] = entry
    yield entry
    with _environment._starts_lock:
        _environment._starts.pop(alice.username, None)


def test_status_while_the_previous_session_ends_is_resuming(client, resuming):
    # Arrange: the fixtures above
    # Act
    body = client.get(STATUS).json()
    # Assert
    assert body["status"] == "resuming"


def test_the_page_says_the_previous_session_is_shutting_down(client, resuming):
    # Arrange: the fixtures above
    # Act
    page = client.get("/apps/workspace/dashboard/").content.decode()
    # Assert
    assert "data-env-resuming" in page


def test_the_page_offers_stop_while_resuming(client, resuming):
    # Arrange: the fixtures above
    # Act
    page = client.get("/apps/workspace/dashboard/").content.decode()
    # Assert
    assert 'action="/apps/workspace/stop/"' in page


def test_a_stop_while_resuming_shows_stopped(client, resuming):
    # Arrange: the fixtures above
    # Act
    client.post("/apps/workspace/stop/")
    # Assert
    assert client.get(STATUS).json()["status"] == "stopped"


# -- stop / delete -------------------------------------------------------------


def test_stop_releases_the_environment(client, alice, served):
    # Arrange
    served.run_environment_for(alice.username, started_at=time.time())
    # Act
    client.post("/apps/workspace/stop/")
    # Assert
    assert not served.holds(alice.username)


def test_status_after_stop_is_stopped(client, alice, served):
    # Arrange
    served.run_environment_for(alice.username, started_at=time.time())
    # Act
    client.post("/apps/workspace/stop/")
    # Assert
    assert client.get(STATUS).json()["status"] == "stopped"


def test_delete_releases_the_environment(client, alice, served):
    # Arrange
    served.run_environment_for(alice.username, started_at=time.time())
    # Act
    client.post("/apps/workspace/delete/")
    # Assert
    assert not served.holds(alice.username)


def test_delete_forgets_the_workspace_record(client, alice, served):
    # Arrange
    from apps.infra.workspace_app.models import UserWorkspace

    UserWorkspace.objects.create(user=alice, is_running=True)
    # Act
    client.post("/apps/workspace/delete/")
    # Assert
    assert not UserWorkspace.objects.filter(user=alice).exists()


def test_the_page_offers_a_delete_control(client, alice, served):
    # Arrange: the fixtures above
    # Act
    html = client.get("/apps/workspace/dashboard/").content.decode()
    # Assert
    assert 'action="/apps/workspace/delete/"' in html


def test_the_page_offers_stop_while_running(client, alice, served):
    # Arrange
    served.run_environment_for(alice.username, started_at=time.time())
    # Act
    html = client.get("/apps/workspace/dashboard/").content.decode()
    # Assert
    assert 'action="/apps/workspace/stop/"' in html


@pytest.mark.parametrize("route", ["start", "stop", "delete"])
def test_a_get_never_changes_the_environment(client, alice, served, route):
    # Arrange: the fixtures above
    # Act
    response = client.get(f"/apps/workspace/{route}/")
    # Assert
    assert response.status_code == 405


@pytest.mark.parametrize("route", ["dashboard", "api/status"])
def test_signed_out_visitors_are_sent_to_sign_in(client, served, route):
    # Arrange: the fixtures above
    # Act
    response = client.get(f"/apps/workspace/{route}/")
    # Assert
    assert response.status_code == 302


# -- isolation between users ---------------------------------------------------


def test_another_users_stop_leaves_my_environment_running(client, alice, served):
    # Arrange
    served.run_environment_for(alice.username, started_at=time.time())
    client.force_login(_user("mallory"))
    # Act
    client.post("/apps/workspace/stop/")
    # Assert
    assert served.holds(alice.username)


def test_another_users_delete_leaves_my_environment_running(client, alice, served):
    # Arrange
    served.run_environment_for(alice.username, started_at=time.time())
    client.force_login(_user("mallory"))
    # Act
    client.post("/apps/workspace/delete/", {"username": alice.username})
    # Assert
    assert served.holds(alice.username)


def test_another_user_sees_only_their_own_state(client, alice, served):
    # Arrange
    served.run_environment_for(alice.username, started_at=time.time())
    client.force_login(_user("mallory"))
    # Act
    body = client.get(STATUS).json()
    # Assert
    assert body["status"] == "stopped"


def test_start_with_someone_elses_project_opens_nothing_of_theirs(
    client, alice, served
):
    # Arrange
    from apps.infra.project_app.models.repository.project import Project

    theirs = Project.objects.create(name="Theirs", slug="theirs", owner=alice)
    client.force_login(_user("mallory"))
    # Act
    client.post("/apps/workspace/start/", {"project": theirs.slug})
    # Assert
    assert not served.holds(alice.username)


# -- user-safe errors ----------------------------------------------------------


def test_a_failed_start_shows_no_server_internals(client, alice, served):
    # Arrange
    from apps.infra.project_app.models.repository.project import Project

    Project.objects.create(name="Mine", slug="mine", owner=alice)
    # Act
    response = client.post("/apps/workspace/start/", follow=True)
    # Assert
    html = response.content.decode().lower()
    assert not [word for word in INTERNALS if word in html]


def test_an_unreachable_service_is_reported_in_plain_words(client, alice, settings):
    # Arrange
    settings.SCITEX_HUB_TERMINAL_BROKER_SOCKET = f"/tmp/stx-none-{uuid4().hex}.sock"
    # Act
    body = client.get(STATUS).json()
    # Assert
    assert body["status"] == "unavailable" and "/tmp" not in body["message"]


def _refusal(username: str):
    from apps.infra.workspace_app.services import environment

    try:
        environment._ask("env_start", username, project_slug="p")
    except environment.EnvironmentUnavailable as exc:
        return exc
    return None


def test_a_start_without_shared_allocations_is_refused(
    client, alice, served, per_tab_mode
):
    # Arrange: per-tab terminal mode has no environment to start.
    # Act
    refused = _refusal(alice.username)
    # Assert
    assert refused is not None


def test_the_refusal_without_shared_allocations_names_no_setting(
    client, alice, served, per_tab_mode
):
    # Arrange: per-tab terminal mode has no environment to start.
    # Act
    refused = _refusal(alice.username)
    # Assert
    assert "SHARED" not in refused.user_message


def test_a_start_that_fails_in_the_broker_is_reported_without_detail(
    client, alice, served, shared_mode
):
    # Arrange: the broker's own start on a host without SLURM.
    from apps.infra.workspace_app.services import environment

    environment._ask(
        "env_start",
        alice.username,
        project_slug="p",
        container_path="/opt/scitex/singularity/current-sandbox",
        user_data_dir="unused",
        project_dir="unused/proj/p",
    )
    deadline = time.time() + 20
    # Act
    body = client.get(STATUS).json()
    while body["status"] == "starting" and time.time() < deadline:
        time.sleep(0.2)
        body = client.get(STATUS).json()
    # Assert
    assert body == {
        "status": "stopped",
        "idle_stop_minutes": body["idle_stop_minutes"],
        "failed": True,
    }


# -- idle pause ----------------------------------------------------------------


def test_an_idle_environment_without_a_terminal_is_stopped(served, settings):
    # Arrange
    limit = settings.SPEND_CONTROLS["idle_stop_minutes"] * 60
    now = time.time()
    served.run_environment_for("idler", started_at=now - limit - 1)
    reaper = IdleReaper(served.broker, clock=lambda: now)
    # Act
    reaper.check_once()
    # Assert
    assert not served.holds("idler")


def test_a_fresh_environment_without_a_terminal_keeps_running(served):
    # Arrange
    now = time.time()
    served.run_environment_for("fresh", started_at=now - 60)
    reaper = IdleReaper(served.broker, clock=lambda: now)
    # Act
    reaper.check_once()
    # Assert
    assert served.holds("fresh")


# -- programmatic run ----------------------------------------------------------


def test_exec_points_programs_at_the_compute_jobs_api(client, alice):
    # Arrange: the fixtures above
    # Act
    response = client.post(
        "/apps/workspace/api/exec/",
        json.dumps({"command": "true"}),
        content_type="application/json",
    )
    # Assert
    assert (response.status_code, response.json()["use"]["path"]) == (
        410,
        "/api/v1/compute/jobs",
    )


# -- account deletion ----------------------------------------------------------


def test_deleting_the_account_releases_the_environment(alice, served):
    # Arrange
    from apps.infra.accounts_app.services.account_deletion import (
        AccountDeletionIncomplete,
        delete_user_account,
    )

    served.run_environment_for(alice.username, started_at=time.time())
    # Act: no Gitea here, so that later step reports the deletion incomplete.
    try:
        delete_user_account(alice)
    except AccountDeletionIncomplete:
        pass
    # Assert
    assert not served.holds(alice.username)
