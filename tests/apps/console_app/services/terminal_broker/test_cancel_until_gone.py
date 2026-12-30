"""A cancelled workspace job is cancelled again until SLURM no longer runs it.

A ``scancel`` that times out on a busy controller may never arrive. Before,
the cancel was sent again only when the user started the workspace again;
otherwise the job kept its node (and billed) until its time limit.

The scheduler here is a pair of real executables on PATH (``scancel`` and
``squeue``) that keep the job's state in a file, so the real subprocess calls
run end to end. No mocks.
"""

from __future__ import annotations

import logging
import os
import stat
from pathlib import Path

import pytest

from apps.workspace.console_app.services.terminal_broker import _retiring

JOB = "4242"
USER = "cancel-test-user"


def _write_exe(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


@pytest.fixture
def scheduler(tmp_path):
    """A scheduler whose job ends on the N-th scancel (N in ``ends_on``;
    0 = never). ``calls`` counts the scancels it received."""
    state = tmp_path / "state"
    calls = tmp_path / "calls"
    ends_on = tmp_path / "ends_on"
    state.write_text("RUNNING")
    calls.write_text("")
    ends_on.write_text("1")
    _write_exe(
        tmp_path / "scancel",
        f'echo x >> "{calls}"\n'
        f'n=$(wc -l < "{calls}"); e=$(cat "{ends_on}")\n'
        f'if [ "$e" != 0 ] && [ "$n" -ge "$e" ]; then : > "{state}"; fi\n',
    )
    _write_exe(tmp_path / "squeue", f'cat "{state}"\n')
    old_path = os.environ["PATH"]
    os.environ["PATH"] = f"{tmp_path}{os.pathsep}{old_path}"

    class Scheduler:
        def end_on(self, n: int) -> None:
            ends_on.write_text(str(n))

        def cancels(self) -> int:
            return len(calls.read_text().splitlines())

    yield Scheduler()
    os.environ["PATH"] = old_path
    _retiring._forget(USER, {JOB})


def _run(**kw) -> bool:
    # A run that succeeds ends at once; 60 s only spares a loaded CI runner,
    # where starting six real processes took more than 3 s (2026-12-23).
    return _retiring.cancel_until_gone(
        USER, JOB, timeout=kw.get("timeout", 60.0), poll=0.02, recancel_every=0.05
    )


def test_a_job_that_ends_on_the_first_cancel_is_confirmed(scheduler):
    # Arrange
    scheduler.end_on(1)
    # Act
    confirmed = _run()
    # Assert
    assert confirmed is True


def test_a_job_that_ends_on_the_first_cancel_is_cancelled_once(scheduler):
    # Arrange
    scheduler.end_on(1)
    # Act
    _run()
    # Assert
    assert scheduler.cancels() == 1


def test_a_lost_cancel_is_sent_again_until_the_job_ends(scheduler):
    # Arrange: the first two cancels never reach the controller
    scheduler.end_on(3)
    # Act
    confirmed = _run()
    # Assert
    assert (confirmed, scheduler.cancels()) == (True, 3)


def test_a_job_that_never_ends_gives_up_after_the_timeout(scheduler):
    # Arrange
    scheduler.end_on(0)
    # Act
    confirmed = _run(timeout=0.3)
    # Assert
    assert confirmed is False


def test_a_job_that_never_ends_raises_an_alert(scheduler, caplog):
    # Arrange
    scheduler.end_on(0)
    # Act
    with caplog.at_level(logging.ERROR):
        _run(timeout=0.3)
    # Assert
    assert any(
        r.levelno == logging.ERROR and JOB in r.getMessage() for r in caplog.records
    )


def test_the_job_is_retiring_while_it_is_cancelled(scheduler):
    # Arrange: a start meanwhile must wait for it, not attach to it
    scheduler.end_on(0)
    # Act
    _run(timeout=0.1)
    # Assert
    assert JOB in _retiring.retiring(USER)
