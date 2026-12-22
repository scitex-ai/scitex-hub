#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""``_run_streaming_cmd`` enforces its timeout even when the process is silent.

WHY THIS TEST EXISTS. The deadline was checked only inside
``for raw_line in proc.stdout:``, so a process that printed nothing, or
stopped printing, blocked the read forever and was never killed. Writer's
full compile, ``run_in_user_allocation`` and the pane container tools all
rely on this timeout.

No mocks: real child processes started with ``sys.executable``.
"""

from __future__ import annotations

import sys
import time

import pytest

from apps.workspace.console_app.services.apptainer_runner import _run_streaming_cmd

_TIMEOUT_S = 2
#: Far below the 120 s the processes would sleep, so passing proves the kill;
#: far above the timeout, because a loaded CI machine needed 7 s.
_KILLED_WITHIN_S = 40


@pytest.fixture(scope="module")
def silent_run(tmp_path_factory):
    cwd = tmp_path_factory.mktemp("silent")
    cmd = [sys.executable, "-c", "import time; time.sleep(120)"]
    start = time.monotonic()
    result = _run_streaming_cmd(cmd, cwd, _TIMEOUT_S, None)
    return result, time.monotonic() - start


@pytest.fixture(scope="module")
def print_then_sleep_run(tmp_path_factory):
    cwd = tmp_path_factory.mktemp("print_then_sleep")
    code = "import time; print('started', flush=True); time.sleep(120)"
    return _run_streaming_cmd([sys.executable, "-c", code], cwd, _TIMEOUT_S, None)


@pytest.fixture(scope="module")
def child_holds_stdout_run(tmp_path_factory):
    # A parent that starts a silent child sharing its stdout, as apptainer
    # and srun do: killing only the parent would leave the pipe open.
    cwd = tmp_path_factory.mktemp("child_holds_stdout")
    code = (
        "import subprocess, sys, time; "
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)']); "
        "time.sleep(120)"
    )
    start = time.monotonic()
    _run_streaming_cmd([sys.executable, "-c", code], cwd, _TIMEOUT_S, None)
    return time.monotonic() - start


def test_children_holding_stdout_are_killed_too(child_holds_stdout_run):
    # Arrange
    elapsed = child_holds_stdout_run
    # Act
    returned_in_time = elapsed < _KILLED_WITHIN_S
    # Assert
    assert returned_in_time, f"returned after {elapsed:.1f}s"


def test_silent_process_is_killed_near_the_deadline(silent_run):
    # Arrange
    _, elapsed = silent_run
    # Act
    returned_in_time = elapsed < _KILLED_WITHIN_S
    # Assert
    assert returned_in_time, f"returned after {elapsed:.1f}s"


def test_silent_process_reports_returncode_minus_one(silent_run):
    # Arrange
    result, _ = silent_run
    # Act
    returncode = result["returncode"]
    # Assert
    assert returncode == -1


def test_silent_process_stderr_says_timed_out(silent_run):
    # Arrange
    result, _ = silent_run
    # Act
    stderr = result["stderr"]
    # Assert
    assert "Timed out" in stderr


def test_output_printed_before_the_stall_is_kept(print_then_sleep_run):
    # Arrange
    result = print_then_sleep_run
    # Act
    stdout = result["stdout"]
    # Assert
    assert stdout == "started"


def test_fast_process_still_succeeds_with_its_output(tmp_path):
    # Arrange
    cmd = [sys.executable, "-c", "print('hello')"]
    # Act
    result = _run_streaming_cmd(cmd, tmp_path, 30, None)
    # Assert
    assert (result["success"], result["stdout"]) == (True, "hello")
