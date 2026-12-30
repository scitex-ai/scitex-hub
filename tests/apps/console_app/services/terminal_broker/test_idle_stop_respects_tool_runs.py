"""The idle stop counts the Hub's own runs in a Workspace as activity.

Dev, 2026-12-22 (idle limit 2 min): every Workspace used only by the AI pane
was stopped as idle, job 363 in the middle of a tool run (step CANCELLED,
exit 143). The idle clock knew the allocation's start and its terminals only.

The runs are real ``run_in_user_allocation`` calls with an ``srun`` on PATH
that prints and waits; a reaper check made from the run's own output callback
happens while the run is in progress. The reaper, allocation, launch records
and the caller in another process are real; the broker and PTY are the
suite's existing stand-ins. No mocks.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.utils import timezone

from apps.infra.spend_app.services.policy import Run, RunningVerdict
from apps.workspace.console_app.models import WorkloadSession
from apps.workspace.console_app.services.apptainer_runner import (
    run_in_user_allocation,
)
from apps.workspace.console_app.services.terminal_broker.allocation import (
    Allocation,
    AllocationState,
)
from apps.workspace.console_app.services.terminal_broker.idle_reaper import IdleReaper
from tests.apps.spend_app.test_dunning_cancellation_idle import _FakeBroker, _FakePTY

REPO = Path(__file__).resolve().parents[5]
JOB = "4242"
HOUR = 3600
LIMIT = 30 * 60


def _allow(_username):
    return RunningVerdict(Run.RUN)


def _cap_reached(_username):
    return RunningVerdict(Run.STOP, "spend_cap_reached")


def _restricted(_username):
    return RunningVerdict(Run.STOP, "account_restricted")


class _Workspace:
    """One user's running Workspace, started an hour ago, and its reaper."""

    def __init__(self, terminals: int = 0):
        self.user = User.objects.create_user(f"busy-{uuid.uuid4().hex[:10]}")
        self.ptys = [
            _FakePTY(self.user.username, time.time() - HOUR) for _ in range(terminals)
        ]
        self.row = WorkloadSession.objects.create(
            user=self.user,
            workload=WorkloadSession.WORKLOAD_TERMINAL,
            scheduler_job_id=JOB,
            host="test-host",
            started_at=timezone.now() - timedelta(hours=1),
        )
        self.broker = _FakeBroker(self.ptys)
        alloc = Allocation(
            username=self.user.username,
            project_slug="p",
            container_path="unused.sif",
            host_user_dir=Path("unused"),
            host_project_dir=Path("unused"),
        )
        alloc.state = AllocationState.READY
        alloc.started_at = time.time() - HOUR
        self.broker.allocations[alloc.allocation_id] = alloc
        self.broker.alloc_index[(self.user.username,)] = alloc.allocation_id

    def check(self, *, after: float = 0.0, verdict=_allow) -> None:
        """One reaper check, *after* seconds from now."""
        now = time.time() + after
        IdleReaper(self.broker, clock=lambda: now, verdict_fn=verdict).check_once()

    @property
    def running(self) -> bool:
        return (self.user.username,) in self.broker.alloc_index

    @property
    def stop_reason(self) -> str:
        return WorkloadSession.objects.get(pk=self.row.pk).stop_reason

    def run(self, cwd: Path, on_line=None) -> dict:
        return run_in_user_allocation(
            self.user.username, ["true"], cwd, timeout=60, log_callback=on_line,
            job_id=JOB,
        )  # fmt: skip


@pytest.fixture(autouse=True)
def limits(settings):
    settings.SPEND_CONTROLS = {
        **settings.SPEND_CONTROLS,
        "idle_stop_minutes": LIMIT // 60,
        "idle_warning_minutes": 5,
    }
    return settings.SPEND_CONTROLS


@pytest.fixture
def srun(fake_slurm):
    """``srun`` prints ``started``, waits, prints ``ended``."""

    def _set(seconds: float = 0) -> None:
        exe = fake_slurm.bin / "srun"
        exe.write_text(f"#!/bin/sh\necho started\nsleep {seconds}\necho ended\n")

    _set()
    return _set


# --- a run in progress ------------------------------------------------------


@pytest.mark.django_db
def test_a_workspace_running_a_tool_is_not_stopped_as_idle(srun, tmp_path):
    # Arrange
    workspace = _Workspace()
    seen = []

    def on_line(_line):
        workspace.check()
        seen.append(workspace.running)

    # Act
    workspace.run(tmp_path, on_line)
    # Assert
    assert seen == [True, True]


@pytest.mark.django_db(transaction=True)
def test_a_run_longer_than_the_idle_limit_is_not_stopped(srun, limits, tmp_path):
    # Arrange: a limit of 3 s, checked 6 s into the run.
    limits["idle_stop_minutes"] = 3 / 60
    srun(6)
    workspace = _Workspace()
    seen = {}

    def on_line(line):
        workspace.check()
        seen[line] = workspace.running

    # Act
    workspace.run(tmp_path, on_line)
    # Assert
    assert seen["ended"]


@pytest.mark.django_db
def test_an_idle_terminal_beside_a_running_tool_is_not_stopped(srun, tmp_path):
    # Arrange
    workspace = _Workspace(terminals=1)
    # Act
    workspace.run(tmp_path, lambda _line: workspace.check())
    # Assert
    assert not workspace.ptys[0].closed


@pytest.mark.django_db
def test_an_idle_terminal_beside_a_running_tool_is_not_warned(srun, tmp_path):
    # Arrange: past the warning (25 min), before the stop (30 min).
    workspace = _Workspace(terminals=1)
    workspace.ptys[0].last_activity = time.time() - 26 * 60
    # Act
    workspace.run(tmp_path, lambda _line: workspace.check())
    # Assert
    assert workspace.broker.sent == []


# --- after a run ------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_the_idle_clock_restarts_when_a_run_ends(srun, limits, tmp_path):
    # Arrange: a 2 s run under a 9 s limit, checked 8 s after its end, which
    # is more than the limit after its start.
    limits["idle_stop_minutes"] = 9 / 60
    srun(2)
    workspace = _Workspace()
    workspace.run(tmp_path)
    # Act
    workspace.check(after=8)
    # Assert
    assert workspace.running


@pytest.mark.django_db
def test_a_workspace_idle_since_its_last_run_is_stopped(srun, tmp_path):
    # Arrange
    workspace = _Workspace()
    workspace.run(tmp_path)
    # Act
    workspace.check(after=LIMIT + 1)
    # Assert
    assert workspace.stop_reason == "idle"


@pytest.mark.django_db
def test_a_workspace_never_used_is_still_stopped(srun):
    # Arrange
    workspace = _Workspace()
    # Act
    workspace.check()
    # Assert
    assert workspace.stop_reason == "idle"


# --- the caller is another process ------------------------------------------

_CALLER = """
import sys, django
django.setup()
from pathlib import Path
from apps.workspace.console_app.services.apptainer_runner import run_in_user_allocation
run_in_user_allocation(sys.argv[1], ["true"], Path(sys.argv[2]), timeout=600,
                       log_callback=lambda line: print(line, flush=True), job_id=sys.argv[3])
"""


@pytest.fixture
def caller(srun, tmp_path):
    """Start a run in a separate process; returns it once the run is going."""
    srun(120)
    started = []

    def _start(workspace: _Workspace) -> subprocess.Popen:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-c",
                _CALLER,
                workspace.user.username,
                str(tmp_path),
                JOB,
            ],
            env={
                **os.environ,
                "DJANGO_SETTINGS_MODULE": "config.settings.settings_dev",
                "SCITEX_HUB_DB_NAME_DEV": connection.settings_dict["NAME"],
                "PYTHONPATH": f"{REPO / 'src'}{os.pathsep}{REPO}",
            },
            cwd=REPO,
            stdout=subprocess.PIPE,
            text=True,
        )
        started.append(proc)
        if not any(line.strip() == "started" for line in proc.stdout):
            raise RuntimeError(f"the caller ended early: exit {proc.wait()}")
        return proc

    yield _start
    for proc in started:
        proc.kill()
        proc.wait()
        proc.stdout.close()


@pytest.mark.django_db(transaction=True)
def test_a_run_of_another_process_keeps_the_workspace(caller):
    # Arrange
    workspace = _Workspace()
    caller(workspace)
    # Act
    workspace.check()
    # Assert
    assert workspace.running


@pytest.mark.django_db(transaction=True)
def test_a_run_whose_caller_was_killed_stops_protecting(caller):
    # Arrange: killed mid-run, so nothing recorded an end; its timeout is 600 s.
    workspace = _Workspace()
    proc = caller(workspace)
    proc.send_signal(signal.SIGKILL)
    proc.wait()
    # Act
    workspace.check(after=LIMIT + 1)
    # Assert
    assert workspace.stop_reason == "idle"


@pytest.mark.django_db(transaction=True)
def test_a_caller_hung_past_its_timeout_stops_reporting_activity(limits):
    # Arrange: a beat every second, for a run bounded at one second.
    from apps.workspace.console_app.services import workspace_activity

    limits["idle_stop_minutes"] = 3 / 60
    workspace = _Workspace()
    # Act
    with workspace_activity.tool_run(JOB, timeout=1, grace=0):
        time.sleep(5)
        silent = time.time() - workspace_activity.last_activity(workspace.user.username)
    # Assert
    assert silent > 2


# --- spend cap and restricted account: a busy Workspace is stopped ----------


@pytest.mark.django_db
@pytest.mark.parametrize("terminals", [0, 1])
@pytest.mark.parametrize(
    "verdict, reason",
    [(_cap_reached, "spend_cap"), (_restricted, "restricted")],
    ids=["cap", "restricted"],
)
def test_a_busy_workspace_is_stopped_by_a_spend_verdict(
    srun, tmp_path, terminals, verdict, reason
):
    # Arrange
    workspace = _Workspace(terminals=terminals)
    # Act
    workspace.run(tmp_path, lambda _line: workspace.check(verdict=verdict))
    # Assert
    assert workspace.stop_reason == reason


# EOF
