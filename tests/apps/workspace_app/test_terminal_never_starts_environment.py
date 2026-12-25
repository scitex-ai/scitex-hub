"""Connecting a terminal never starts the computing environment.

The environment (the user's SLURM job) is billed while it runs. The Hub shell
reconnects its terminal on every page, so a terminal that started the
environment undid the idle stop, Stop and "Delete workspace" as soon as the
user opened any page. Only an explicit start may start it: the Workspace
page's Start, the stopped terminal's Start (``"start": true``), Restart after
a session ended, or an SSH login.

Real ``TerminalBroker`` state and handlers, real ``Allocation`` / ``Shell`` /
``TerminalSession`` objects and a real socket pair for what the broker tells
the terminal. SLURM is not installed where this runs, so an explicit start
fails the way it does on a server without compute -- that is the evidence the
start was attempted. No mocks.
"""

from __future__ import annotations

import json
import socket
import struct
import time
from pathlib import Path
from uuid import uuid4

import pytest

from apps.workspace.console_app.services.terminal_broker import _environment
from apps.workspace.console_app.services.terminal_broker._handlers_legacy import (
    handle_spawn_legacy,
)
from apps.workspace.console_app.services.terminal_broker._handlers_shared import (
    handle_spawn_shared,
    handle_stop_allocation,
)
from apps.workspace.console_app.services.terminal_broker._shell_recovery import (
    _make_shell_exit_cb,
)
from apps.workspace.console_app.services.terminal_broker._start_intent import (
    ENVIRONMENT_STOPPED,
)
from apps.workspace.console_app.services.terminal_broker.allocation import (
    Allocation,
    AllocationState,
)
from apps.workspace.console_app.services.terminal_broker.broker import TerminalBroker
from apps.workspace.console_app.services.terminal_broker.session import SessionState
from apps.workspace.console_app.services.terminal_broker.shell import Shell

pytestmark = pytest.mark.django_db


def _username() -> str:
    return f"tn-{uuid4().hex[:10]}"


def _spawn_msg(username: str, **extra) -> dict:
    msg = {
        "action": "spawn",
        "username": username,
        "user_data_dir": "/nonexistent/user",
        "project_dir": "/nonexistent/user/proj/p",
        "container_path": "/opt/scitex/singularity/current-sandbox",
        "project_slug": "p",
        "screen_session": "scitex-0",
        "provider": "",
    }
    msg.update(extra)
    return msg


@pytest.fixture
def broker(tmp_path):
    broker = TerminalBroker(socket_path=str(tmp_path / "unused.sock"))
    yield broker
    with broker.lock:
        shells = list(broker.shells.values()) + list(broker.sessions.values())
    for pty in shells:
        pty.close()


@pytest.fixture
def page_socket():
    """The broker's end of a real connection to a terminal page."""
    page_side, broker_side = socket.socketpair()
    yield broker_side
    page_side.close()
    broker_side.close()


def _running(broker, username: str) -> Allocation:
    alloc = Allocation(
        username=username,
        project_slug="p",
        container_path="unused.sif",
        host_user_dir=Path("unused"),
        host_project_dir=Path("unused"),
    )
    alloc.state = AllocationState.READY
    alloc.started_at = time.time()
    with broker.lock:
        broker.allocations[alloc.allocation_id] = alloc
        broker.alloc_index[(username,)] = alloc.allocation_id
    return alloc


def _shell_in(broker, alloc: Allocation) -> Shell:
    shell = Shell(
        shell_id=str(uuid4()),
        allocation_id=alloc.allocation_id,
        username=alloc.username,
        screen_session="scitex-0",
        command=["true"],
    )
    shell.state = SessionState.RUNNING
    with broker.lock:
        broker.shells[shell.pty_id] = shell
        broker.shell_index[(alloc.username, "scitex-0")] = shell.pty_id
    return shell


def _read_message(sock: socket.socket) -> dict:
    sock.settimeout(2)
    (length,) = struct.unpack(">I", sock.recv(4))
    data = b""
    while len(data) < length:
        data += sock.recv(length - len(data))
    return json.loads(data)


# -- shared mode (one environment per user) -----------------------------------


def test_a_terminal_on_a_stopped_workspace_is_told_it_is_stopped(broker):
    # Arrange
    username = _username()
    # Act
    answer = handle_spawn_shared(broker, _spawn_msg(username), None)
    # Assert
    assert answer.get("code") == ENVIRONMENT_STOPPED


def test_a_terminal_on_a_stopped_workspace_starts_no_environment(broker):
    # Arrange
    username = _username()
    # Act
    handle_spawn_shared(broker, _spawn_msg(username), None)
    # Assert
    assert broker.allocations == {}


def test_a_terminal_after_stop_starts_no_environment(broker):
    # Arrange
    username = _username()
    _running(broker, username)
    handle_stop_allocation(broker, {"username": username})
    # Act
    handle_spawn_shared(broker, _spawn_msg(username), None)
    # Assert
    assert (username,) not in broker.alloc_index


def test_a_terminal_after_stop_is_told_it_is_stopped(broker):
    # Arrange
    username = _username()
    _running(broker, username)
    handle_stop_allocation(broker, {"username": username})
    # Act
    answer = handle_spawn_shared(broker, _spawn_msg(username), None)
    # Assert
    assert answer.get("code") == ENVIRONMENT_STOPPED


def test_the_users_start_passes_the_gate(broker):
    # Arrange
    username = _username()
    # Act: no SLURM here, so the start itself fails -- but it is attempted
    answer = handle_spawn_shared(broker, _spawn_msg(username, start=True), None)
    # Assert
    assert answer.get("code") != ENVIRONMENT_STOPPED


def test_a_truthy_non_boolean_start_is_not_a_start(broker):
    # Arrange
    username = _username()
    # Act
    answer = handle_spawn_shared(broker, _spawn_msg(username, start="yes"), None)
    # Assert
    assert answer.get("code") == ENVIRONMENT_STOPPED


def test_a_terminal_attaches_to_a_running_environment(broker, page_socket):
    # Arrange
    username = _username()
    _running(broker, username)
    # Act: no srun here, so the shell itself ends at once -- but it is not refused
    answer = handle_spawn_shared(broker, _spawn_msg(username), page_socket)
    # Assert
    assert answer.get("code") != ENVIRONMENT_STOPPED


def test_a_terminal_opened_right_after_start_waits_for_that_start(broker):
    # Arrange: the Workspace page's Start, before its allocation is registered
    username = _username()
    with _environment._starts_lock:
        _environment._starts[username] = {
            "since": time.time(),
            "error": "",
            "done": False,
        }
    try:
        # Act
        answer = handle_spawn_shared(broker, _spawn_msg(username), None)
    finally:
        with _environment._starts_lock:
            _environment._starts.pop(username, None)
    # Assert
    assert answer.get("code") != ENVIRONMENT_STOPPED


def test_a_finished_failed_start_does_not_keep_the_gate_open(broker):
    # Arrange
    username = _username()
    with _environment._starts_lock:
        _environment._starts[username] = {
            "since": time.time(),
            "error": "Startup error",
            "done": True,
        }
    try:
        # Act
        answer = handle_spawn_shared(broker, _spawn_msg(username), None)
    finally:
        with _environment._starts_lock:
            _environment._starts.pop(username, None)
    # Assert
    assert answer.get("code") == ENVIRONMENT_STOPPED


# -- a stop tells the open terminals ------------------------------------------


def test_stop_tells_an_open_terminal_the_workspace_is_stopped(broker):
    # Arrange
    username = _username()
    shell = _shell_in(broker, _running(broker, username))
    page_side, broker_side = socket.socketpair()
    shell.client_socket = broker_side
    # Act
    handle_stop_allocation(broker, {"username": username})
    # Assert
    try:
        assert _read_message(page_side)["state"] == ENVIRONMENT_STOPPED
    finally:
        page_side.close()
        broker_side.close()


# -- a session that ended by itself is not restarted --------------------------


def test_an_ended_environment_is_not_restarted_automatically(broker):
    # Arrange: the job is gone (no job id: squeue cannot find it)
    username = _username()
    alloc = _running(broker, username)
    shell = _shell_in(broker, alloc)
    on_exit = _make_shell_exit_cb(broker, None)
    # Act
    on_exit(shell.pty_id)
    time.sleep(2.5)  # the old automatic recovery fired after 2 s
    # Assert
    assert (username,) not in broker.alloc_index


def test_an_ended_environment_reads_as_stopped(broker):
    # Arrange
    username = _username()
    alloc = _running(broker, username)
    shell = _shell_in(broker, alloc)
    _make_shell_exit_cb(broker, None)(shell.pty_id)
    # Act
    answer = handle_spawn_shared(broker, _spawn_msg(username), None)
    # Assert
    assert answer.get("code") == ENVIRONMENT_STOPPED


# -- per-tab mode (legacy) ----------------------------------------------------


def test_per_tab_mode_a_terminal_without_start_is_told_it_is_stopped(broker):
    # Arrange
    username = _username()
    # Act
    answer = handle_spawn_legacy(broker, _spawn_msg(username), None)
    # Assert
    assert answer.get("code") == ENVIRONMENT_STOPPED


def test_per_tab_mode_a_terminal_without_start_runs_nothing(broker):
    # Arrange
    username = _username()
    # Act
    handle_spawn_legacy(broker, _spawn_msg(username), None)
    # Assert
    assert broker.sessions == {}


def test_per_tab_mode_the_users_start_passes_the_gate(broker):
    # Arrange
    username = _username()
    # Act
    answer = handle_spawn_legacy(broker, _spawn_msg(username, start=True), None)
    # Assert
    assert answer.get("code") != ENVIRONMENT_STOPPED


# -- the SSH login is an explicit start ---------------------------------------


def test_an_ssh_login_asks_the_broker_to_start(tmp_path):
    # Arrange: a real broker-side socket that records the spawn message
    from apps.infra.workspace_app.services.ssh_gateway.broker_client import (
        SyncBrokerClient,
    )

    path = f"/tmp/stx-ssh-{uuid4().hex[:12]}.sock"
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(path)
    server.listen(1)
    client = SyncBrokerClient(socket_path=path)
    client.connect()
    conn, _ = server.accept()
    conn.sendall(struct.pack(">I", 2) + b"{}")  # any answer ends spawn()
    try:
        # Act
        client.spawn("u", "/d", "/d/proj/p", "/c.sif", "p")
        sent = _read_message(conn)
    finally:
        client.close()
        conn.close()
        server.close()
        Path(path).unlink(missing_ok=True)
    # Assert
    assert sent["start"] is True
