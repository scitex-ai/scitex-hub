"""Re-review: a cancel never waits behind a submit's squeue + sbatch.

The submit holds no state lock while sbatch runs. A cancel that arrives
meanwhile returns at once, and the submit then scancels its own new job and
fails, so no job of the session outlives the cancel. Real helper functions,
real fake-host scripts (sbatch sleeps 8 s), no patching. The property is
checked by ordering (the submit is still inside sbatch when the cancel
returns), not by wall-clock seconds, so a loaded CI runner cannot fail it.
"""

from __future__ import annotations

import threading
import time

import pytest
from scitex_jupyter_helper import jobs
from scitex_jupyter_helper.errors import HelperError
from scitex_jupyter_helper.system import HostCommandError

from .conftest import ME
from .test_jobs import SID, _req, ready  # noqa: F401  (ready is a fixture)

SBATCH_SECONDS = 8
#: Generous: a loaded runner spawns the fake host scripts slowly.
JOIN_SECONDS = 60


@pytest.fixture
def cancel_during_slow_submit(ready):  # noqa: F811
    """Start a submit whose sbatch takes 8 s, cancel it mid-sbatch.

    Returns (submit_still_running, cancel_reply, submit_error, host)."""
    (ready.log / "slow-sbatch").write_text(str(SBATCH_SECONDS))
    ready.set_squeue([("4242", ME, jobs.job_name(SID))])  # SLURM knows the new job
    errors: list[BaseException] = []

    def submit():
        try:
            jobs.submit(ready.cfg, ready.state(), _req())
        except BaseException as exc:  # recorded for the assertions
            errors.append(exc)

    thread = threading.Thread(target=submit)
    thread.start()
    deadline = time.monotonic() + 5
    while not (ready.log / "sbatch-0.argv").exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    reply = jobs.cancel(ready.cfg, ready.state(), SID)
    submit_still_running = thread.is_alive()
    thread.join(timeout=JOIN_SECONDS)
    return submit_still_running, reply, (errors[0] if errors else None), ready


def test_a_cancel_returns_without_waiting_for_sbatch(cancel_during_slow_submit):
    # Arrange
    submit_still_running, _, _, _ = cancel_during_slow_submit
    # Act
    waited_for_sbatch = not submit_still_running
    # Assert
    assert not waited_for_sbatch


def test_a_job_submitted_after_its_cancel_is_scancelled(cancel_during_slow_submit):
    # Arrange
    _, _, _, host = cancel_during_slow_submit
    # Act
    calls = host.calls()
    # Assert
    assert "scancel 4242" in calls


def test_the_cancelled_submit_reports_failure_not_a_live_session(
    cancel_during_slow_submit,
):
    # Arrange
    _, _, error, _ = cancel_during_slow_submit
    # Act
    code = getattr(error, "code", None)
    # Assert
    assert code == "cancelled_during_submit"


def test_the_cancelled_session_is_recorded_inactive(cancel_during_slow_submit):
    # Arrange
    _, _, _, host = cancel_during_slow_submit
    # Act
    with host.state().locked() as data:
        record = dict(data["jobs"][SID])
    # Assert
    assert (record["active"], record["job_id"]) == (False, "4242")


def test_a_failed_sbatch_releases_its_reservation(ready):  # noqa: F811
    # Arrange
    (ready.log / "sbatch-fail").write_text("")
    try:
        jobs.submit(ready.cfg, ready.state(), _req())
    except (HelperError, HostCommandError):
        pass  # the refusal itself is covered in test_jobs
    # Act
    with ready.state().locked() as data:
        reserved = SID in data["jobs"]
    # Assert
    assert reserved is False


# -- re-review 2: never inactive while the job may run ------------------------------


@pytest.fixture
def cancel_whose_scancel_fails(ready):  # noqa: F811
    """A cancel during sbatch, and the submit's own scancel then fails."""
    ready.set_squeue([("4242", ME, jobs.job_name(SID))])
    (ready.log / "scancel-fail").write_text("")
    (ready.log / "slow-sbatch").write_text("1")
    thread = threading.Thread(target=lambda: _quietly(jobs.submit, ready.cfg, ready.state(), _req()))
    thread.start()
    deadline = time.monotonic() + 5
    while not (ready.log / "sbatch-0.argv").exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    jobs.cancel(ready.cfg, ready.state(), SID)
    thread.join(timeout=JOIN_SECONDS)
    return ready


def _quietly(fn, *args):
    try:
        fn(*args)
    except Exception:
        pass


def _record(host):
    with host.state().locked() as data:
        return dict(data["jobs"][SID])


def test_a_failed_post_sbatch_scancel_keeps_the_record_active(cancel_whose_scancel_fails):
    # Arrange
    host = cancel_whose_scancel_fails
    # Act
    record = _record(host)
    # Assert
    assert (record["active"], record.get("cancel_requested")) == (True, True)


def test_the_sweep_retries_an_unconfirmed_scancel(cancel_whose_scancel_fails):
    # Arrange
    from scitex_jupyter_helper.sweep import sweep

    host = cancel_whose_scancel_fails
    (host.log / "scancel-fail").unlink()
    # Act
    sweep(host.cfg, host.state())
    # Assert
    assert _record(host)["active"] is False


def test_a_purged_job_in_the_list_does_not_hide_live_jobs(ready):  # noqa: F811
    # Arrange: SLURM rejects the whole -j list when one id is purged.
    sid2 = "1c4a7a8f-2b3c-4d4e-9f00-123456789abc"
    ready.seed_state("jobs", {
        SID: {"job_id": "4242", "uid": ME, "gid": 1, "project_id": 7, "active": True, "submitted_at": 1},
        sid2: {"job_id": "9999", "uid": ME, "gid": 1, "project_id": 7, "active": True, "submitted_at": 1},
    })  # fmt: skip
    ready.set_squeue([("4242", ME, jobs.job_name(SID))])
    (ready.etc / "squeue-strict").write_text("")
    # Act
    jobs.refresh_active(ready.cfg, ready.state())
    # Assert
    assert _record(ready)["active"] is True
