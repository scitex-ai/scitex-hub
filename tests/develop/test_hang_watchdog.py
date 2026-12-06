"""The pytest hang watchdog turns a process that never exits into a fast,
diagnosable failure (card hub-ci-audit-test-70min-timeout-20261206).

The child below reproduces the CI shape: a non-daemon thread that never
finishes keeps the interpreter alive at exit, exactly like a leaked worker
thread holding an xdist worker past session end.
"""

import subprocess
import sys
from pathlib import Path

import pytest

from tests.hang_watchdog import (
    WATCHDOG_DIR_ENV,
    WATCHDOG_ENV,
    WATCHDOG_EXIT_STATUS,
    start_hang_watchdog,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

_HANGING_CHILD = """
import threading
from tests.hang_watchdog import start_hang_watchdog

start_hang_watchdog()
never = threading.Event()
threading.Thread(target=never.wait, name="leaked-non-daemon").start()
"""


@pytest.fixture(scope="module")
def dump_dir(tmp_path_factory):
    return tmp_path_factory.mktemp("hang-dumps")


@pytest.fixture(scope="module")
def hung_child(dump_dir):
    """Run the hanging child once with a 1 s watchdog; return its result."""
    env = {
        "PATH": "/usr/bin:/bin",
        WATCHDOG_ENV: "1",
        WATCHDOG_DIR_ENV: str(dump_dir),
        "PYTEST_XDIST_WORKER": "gw0",
    }
    return subprocess.run(
        [sys.executable, "-c", _HANGING_CHILD],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.guards(
    defect="an xdist process that never exits held the CI job for 90 min, no trace"
)
def test_hung_process_exits_with_watchdog_status(hung_child):
    # Arrange
    expected = WATCHDOG_EXIT_STATUS
    # Act
    got = hung_child.returncode
    # Assert
    assert got == expected, hung_child.stderr


def test_hung_process_names_its_leaked_non_daemon_thread(hung_child):
    # Arrange
    expected = "thread 'leaked-non-daemon'"
    # Act
    lines = hung_child.stderr.splitlines()
    # Assert
    assert any(expected in line and "daemon=False" in line for line in lines)


def test_hung_process_dumps_the_stack_of_the_hung_thread(hung_child):
    # Arrange
    expected = "in wait"
    # Act
    dump = hung_child.stderr
    # Assert
    assert expected in dump, dump


def test_hung_process_writes_the_dump_to_a_file(hung_child, dump_dir):
    # Arrange
    expected = "thread 'leaked-non-daemon'"
    # Act
    dumps = "".join(p.read_text() for p in dump_dir.glob("hang-gw0-*.txt"))
    # Assert
    assert expected in dumps, dumps


def test_watchdog_without_env_stays_disarmed():
    # Arrange
    environ = {}
    # Act
    thread = start_hang_watchdog(environ)
    # Assert
    assert thread is None
