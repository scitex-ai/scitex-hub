"""Re-review: a cancel never waits behind a submit's squeue + sbatch.

The submit holds no state lock while sbatch runs. A cancel that arrives
meanwhile returns at once, and the submit then scancels its own new job and
fails, so no job of the session outlives the cancel. Real helper functions,
real fake-host scripts (sbatch sleeps 3 s), no patching.
"""

from __future__ import annotations

import threading
import time

import pytest
from scitex_jupyter_helper import jobs
from scitex_jupyter_helper.errors import HelperError
from scitex_jupyter_helper.system import HostCommandError

from .test_jobs import SID, _req, ready  # noqa: F401  (ready is a fixture)

SBATCH_SECONDS = 3


@pytest.fixture
def cancel_during_slow_submit(ready):  # noqa: F811
    """Start a submit whose sbatch takes 3 s, cancel it mid-sbatch.

    Returns (cancel_seconds, cancel_reply, submit_error, host)."""
    (ready.log / "slow-sbatch").write_text(str(SBATCH_SECONDS))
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
    started = time.monotonic()
    reply = jobs.cancel(ready.cfg, ready.state(), SID)
    seconds = time.monotonic() - started
    thread.join(timeout=10)
    return seconds, reply, (errors[0] if errors else None), ready


def test_a_cancel_returns_without_waiting_for_sbatch(cancel_during_slow_submit):
    # Arrange
    seconds, _, _, _ = cancel_during_slow_submit
    # Act
    waited_for_sbatch = seconds >= SBATCH_SECONDS / 2
    # Assert
    assert not waited_for_sbatch, f"cancel took {seconds:.2f} s"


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
