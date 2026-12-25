"""A start right after a stop resumes cleanly, against the real SLURM scheduler.

A cancelled allocation stays in SLURM while it is released (seconds on a calm
controller, minutes when the job's steps were attached from a host the
controller cannot resolve). A start in that window must not attach to the
dying job, must not submit a second job beside it, and must say it is
resuming. These tests submit real jobs and cancel them; they run only where
``SCITEX_HUB_TEST_REAL_SLURM=1`` and ``sbatch`` exists (a compute host), and
leave no job behind.

Each scenario runs once (module fixture; a real release takes up to KillWait)
and the tests below read what it recorded, one fact each.

Optional: ``SCITEX_HUB_TEST_SLURM_PARTITION`` (default ``compute``),
``SCITEX_HUB_TEST_SLURM_NODELIST`` (pin the jobs to one node).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest

from apps.workspace.console_app.services.terminal_broker import _retiring
from apps.workspace.console_app.services.terminal_broker.slurm_health import (
    terminal_job_name,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("SCITEX_HUB_TEST_REAL_SLURM") != "1" or not shutil.which("sbatch"),
    reason="needs a real SLURM scheduler (SCITEX_HUB_TEST_REAL_SLURM=1 on a compute host)",
)

PARTITION = os.environ.get("SCITEX_HUB_TEST_SLURM_PARTITION", "compute")
NODELIST = os.environ.get("SCITEX_HUB_TEST_SLURM_NODELIST", "")

#: A job that ignores SIGTERM: after a cancel, SLURM holds it (COMPLETING)
#: until KillWait ends and SIGKILL lands -- a real, slow release.
IGNORES_TERM = "trap '' TERM; sleep 170"
PLAIN = "sleep 170"


def _state(job_id: str) -> str:
    out = subprocess.run(
        ["squeue", "--noheader", "-j", job_id, "--format=%T"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return out.stdout.strip()


def _held_by_name(name: str) -> list[str]:
    out = subprocess.run(
        ["squeue", "--noheader", f"--name={name}", "--format=%i"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return out.stdout.split()


class _Throwaway:
    """A terminal identity whose jobs are all cancelled and waited out."""

    def __init__(self):
        self.username = f"rs-{uuid4().hex[:10]}"
        self.name = terminal_job_name(self.username)

    def submit(self, script: str) -> str:
        cmd = [
            "sbatch",
            "--parsable",
            f"--job-name={self.name}",
            f"--partition={PARTITION}",
            "--time=4",
            "--output=/dev/null",
            "--chdir=/tmp",
        ]
        if NODELIST:
            cmd.append(f"--nodelist={NODELIST}")
        out = subprocess.run(
            [*cmd, f"--wrap={script}"], capture_output=True, text=True, timeout=60
        )
        if out.returncode != 0:
            raise RuntimeError(f"sbatch failed: {out.stderr}")
        job_id = out.stdout.strip().split(";")[0]
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and _state(job_id) != "RUNNING":
            time.sleep(1)
        if _state(job_id) != "RUNNING":
            raise RuntimeError(f"job {job_id} did not start")
        return job_id

    def cleanup(self) -> list[str]:
        for job_id in _held_by_name(self.name):
            subprocess.run(["scancel", job_id], capture_output=True, timeout=30)
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline and _held_by_name(self.name):
            time.sleep(2)
        _retiring._forget(self.username, _retiring.retiring(self.username))
        return _held_by_name(self.name)


def _scenario(run):
    """Run ``run(user) -> dict`` once with a throwaway identity; record what
    was left behind."""
    user = _Throwaway()
    try:
        facts = run(user)
    finally:
        left = user.cleanup()
    return SimpleNamespace(**facts, left_behind=left)


# --------------------------------------------------------------------------- #
# settle(): the start path's first step
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def live_job():
    def run(user):
        job = user.submit(PLAIN)
        waited = []
        result = _retiring.settle(
            user.username, timeout=60, on_wait=lambda: waited.append(1)
        )
        return {"job": job, "result": result, "waited": bool(waited)}

    return _scenario(run)


def test_a_live_job_the_broker_did_not_cancel_is_offered_for_attaching(live_job):
    # Arrange
    outcome = live_job
    # Act
    result = outcome.result
    # Assert
    assert result == ([outcome.job], "")


def test_a_live_job_is_offered_without_waiting(live_job):
    # Arrange
    outcome = live_job
    # Act
    waited = outcome.waited
    # Assert
    assert waited is False


@pytest.fixture(scope="module")
def cancelled_job():
    def run(user):
        job = user.submit(IGNORES_TERM)
        _retiring.cancel(user.username, job)
        held_after_cancel = _state(job)
        waited = []
        t0 = time.monotonic()
        result = _retiring.settle(
            user.username, timeout=240, on_wait=lambda: waited.append(1)
        )
        return {
            "job": job,
            "held_after_cancel": held_after_cancel,
            "result": result,
            "seconds": time.monotonic() - t0,
            "waited": bool(waited),
            "state_at_return": _state(job),
            "still_retiring": job in _retiring.retiring(user.username),
        }

    return _scenario(run)


def test_the_cancelled_job_is_still_held_when_the_start_comes(cancelled_job):
    # Arrange
    outcome = cancelled_job
    # Act
    held = outcome.held_after_cancel
    # Assert
    assert held, "SLURM released the job at once; the scenario shows nothing"


def test_a_start_after_a_cancel_offers_no_job_to_attach(cancelled_job):
    # Arrange
    outcome = cancelled_job
    # Act
    result = outcome.result
    # Assert
    assert result == ([], "")


def test_a_start_after_a_cancel_returns_only_once_slurm_released_the_job(
    cancelled_job,
):
    # Arrange
    outcome = cancelled_job
    # Act
    state = outcome.state_at_return
    # Assert
    assert state == ""


def test_a_start_after_a_cancel_reports_that_it_is_waiting(cancelled_job):
    # Arrange
    outcome = cancelled_job
    # Act
    waited = outcome.waited
    # Assert
    assert waited is True


def test_a_released_job_is_no_longer_retiring(cancelled_job):
    # Arrange
    outcome = cancelled_job
    # Act
    still = outcome.still_retiring
    # Assert
    assert still is False


@pytest.fixture(scope="module")
def lost_cancel():
    """A lost scancel reply: the job is ours to cancel but still RUNNING."""

    def run(user):
        job = user.submit(PLAIN)
        _retiring.retire(user.username, job)
        result = _retiring.settle(user.username, timeout=240)
        return {"job": job, "result": result, "state_at_return": _state(job)}

    return _scenario(run)


def test_a_retiring_job_that_still_runs_is_never_offered_for_attaching(lost_cancel):
    # Arrange
    outcome = lost_cancel
    # Act
    result = outcome.result
    # Assert
    assert result == ([], "")


def test_a_cancel_that_never_reached_slurm_is_sent_again(lost_cancel):
    # Arrange
    outcome = lost_cancel
    # Act
    state = outcome.state_at_return
    # Assert
    assert state == ""


@pytest.fixture(scope="module")
def completing_elsewhere():
    """Cancelled outside the broker (a broker restart, the time limit)."""

    def run(user):
        job = user.submit(IGNORES_TERM)
        subprocess.run(["scancel", job], capture_output=True, timeout=30)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and _state(job) not in ("COMPLETING", ""):
            time.sleep(0.5)
        seen = _state(job)
        result = _retiring.settle(user.username, timeout=240)
        return {
            "job": job,
            "seen": seen,
            "result": result,
            "state_at_return": _state(job),
        }

    return _scenario(run)


def test_a_cancelled_job_shows_as_completing_while_it_is_released(
    completing_elsewhere,
):
    # Arrange
    outcome = completing_elsewhere
    # Act
    seen = outcome.seen
    # Assert
    assert seen == "COMPLETING"


def test_a_completing_job_the_broker_lost_track_of_is_waited_for(
    completing_elsewhere,
):
    # Arrange
    outcome = completing_elsewhere
    # Act
    facts = (outcome.result, outcome.state_at_return)
    # Assert
    assert facts == (([], ""), "")


@pytest.fixture(scope="module")
def withdrawn():
    def run(user):
        job = user.submit(IGNORES_TERM)
        _retiring.cancel(user.username, job)
        result = _retiring.settle(
            user.username, timeout=240, keep_waiting=lambda: False
        )
        return {"job": job, "result": result}

    return _scenario(run)


def test_a_withdrawn_start_stops_waiting(withdrawn):
    # Arrange
    outcome = withdrawn
    # Act
    live, reason = outcome.result
    # Assert
    assert (live, "withdrawn" in reason) == (None, True)


@pytest.fixture(scope="module")
def late_submission():
    """A lost sbatch reply: SLURM accepted the job after the client gave up.
    The sweep that follows the failed start cancels it."""

    def run(user):
        job = user.submit(PLAIN)  # the job the broker never heard about
        cancelled = _retiring.sweep_unbound(user.username, seconds=5)
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline and _state(job):
            time.sleep(1)
        return {"job": job, "cancelled": cancelled, "state_after": _state(job)}

    return _scenario(run)


def test_a_job_accepted_after_a_lost_sbatch_reply_is_cancelled(late_submission):
    # Arrange
    outcome = late_submission
    # Act
    facts = (outcome.cancelled, outcome.state_after)
    # Assert
    assert facts == ([outcome.job], "")


def test_no_scenario_leaves_a_job_behind(
    live_job,
    cancelled_job,
    lost_cancel,
    completing_elsewhere,
    withdrawn,
    late_submission,
):
    # Arrange
    outcomes = (
        live_job,
        cancelled_job,
        lost_cancel,
        completing_elsewhere,
        withdrawn,
        late_submission,
    )
    # Act
    left = [o.left_behind for o in outcomes if o.left_behind]
    # Assert
    assert left == []


# --------------------------------------------------------------------------- #
# Through the broker: the Workspace page's start / status / stop handlers
# --------------------------------------------------------------------------- #


def _start_msg(username: str) -> dict:
    return {
        "action": "env_start",
        "username": username,
        "project_slug": "p",
        "container_path": "/opt/scitex/singularity/current-sandbox",
        "user_data_dir": f"/nonexistent/{username}",
        "project_dir": f"/nonexistent/{username}/proj/p",
    }


def _wait_for(predicate, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.5)
    return False


def _start_threads_alive() -> bool:
    return any(t.name == "env-start" and t.is_alive() for t in threading.enumerate())


@pytest.fixture(scope="module")
def resume_then_stop(tmp_path_factory):
    """Start while the previous job is still being released, start again,
    then Stop before it is released."""
    from apps.workspace.console_app.services.terminal_broker import _environment
    from apps.workspace.console_app.services.terminal_broker.broker import (
        TerminalBroker,
    )

    old = os.environ.get("SCITEX_HUB_SLURM_SHARED_ALLOCATION")
    os.environ["SCITEX_HUB_SLURM_SHARED_ALLOCATION"] = "true"
    sock = tmp_path_factory.mktemp("broker") / "unused.sock"
    broker = TerminalBroker(socket_path=str(sock))

    def run(user):
        def state():
            return _environment.handle_env_status(broker, {"username": user.username})[
                "state"
            ]

        old_job = user.submit(IGNORES_TERM)
        _retiring.cancel(user.username, old_job)
        first = _environment.handle_env_start(broker, _start_msg(user.username))
        resuming = _wait_for(lambda: state() == "resuming", 30)
        second = _environment.handle_env_start(broker, _start_msg(user.username))
        _environment.handle_env_stop(broker, {"username": user.username})
        after_stop = state()
        thread_ended = _wait_for(lambda: not _start_threads_alive(), 30)
        return {
            "old_job": old_job,
            "first": first,
            "resuming": resuming,
            "second": second,
            "after_stop": after_stop,
            "thread_ended": thread_ended,
            "held": _held_by_name(user.name),
        }

    try:
        yield _scenario(run)
    finally:
        if old is None:
            os.environ.pop("SCITEX_HUB_SLURM_SHARED_ALLOCATION", None)
        else:
            os.environ["SCITEX_HUB_SLURM_SHARED_ALLOCATION"] = old


def test_a_start_answers_at_once(resume_then_stop):
    # Arrange
    outcome = resume_then_stop
    # Act
    first = outcome.first
    # Assert
    assert first == {"status": "ok", "state": "starting"}


def test_the_status_says_resuming_while_the_previous_session_ends(resume_then_stop):
    # Arrange
    outcome = resume_then_stop
    # Act
    resuming = outcome.resuming
    # Assert
    assert resuming is True


def test_a_second_start_joins_the_first(resume_then_stop):
    # Arrange
    outcome = resume_then_stop
    # Act
    second = outcome.second
    # Assert
    assert second == {"status": "ok", "state": "resuming"}


def test_a_stop_while_resuming_shows_stopped(resume_then_stop):
    # Arrange
    outcome = resume_then_stop
    # Act
    after = outcome.after_stop
    # Assert
    assert after == "stopped"


def test_a_stop_while_resuming_ends_the_start(resume_then_stop):
    # Arrange
    outcome = resume_then_stop
    # Act
    ended = outcome.thread_ended
    # Assert
    assert ended is True


def test_a_stop_while_resuming_submits_nothing(resume_then_stop):
    # Arrange
    outcome = resume_then_stop
    # Act
    new = [j for j in outcome.held if j != outcome.old_job]
    # Assert
    assert new == []


# --------------------------------------------------------------------------- #
# Node readiness looks at the nodes allocations run on, not the whole cluster
# --------------------------------------------------------------------------- #


@pytest.fixture
def test_node():
    """The node the test jobs run on (pinned, or the partition's first)."""
    return (
        NODELIST
        or subprocess.run(
            ["sinfo", "-h", "-N", "-p", PARTITION, "-o", "%N"],
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout.split()[0]
    )


def test_node_readiness_reports_the_pinned_node(test_node):
    from apps.workspace.console_app.services.terminal_broker.slurm_health import (
        _get_node_state,
    )

    # Arrange
    targets = [f"--partition={PARTITION}", f"--nodes={test_node}"]
    # Act
    name, _state = _get_node_state(targets)
    # Assert
    assert name == test_node
