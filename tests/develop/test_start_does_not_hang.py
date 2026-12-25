"""Starting Django never waits for ever, neither in the Hub nor in pytest.

LlmAppConfig.ready() imported litellm in a thread while the other apps' ready()
imported on the main thread. On Python 3.11 the two could block each other: one
pytest-xdist worker never finished starting, the others waited for it, and the
run stood still for 90 minutes without having run a test (2026-12-24).
"""

import signal
import subprocess
import sys
from pathlib import Path

import pytest

from tests._test_postgres import START_LIMIT_ENV

REPO_ROOT = Path(__file__).resolve().parents[2]

_START = """
import sys, threading, traceback

started = []
start = threading.Thread.start

def waited_for():
    # async_to_sync: the main thread waits for the call, nothing runs beside it.
    return any(f.filename.endswith("asgiref/sync.py") for f in traceback.extract_stack())

def record(thread):
    if not waited_for():
        started.append(thread.name)
    start(thread)

threading.Thread.start = record
import django
django.setup()
print("THREADS", [name for name in started if not name.startswith("scitex-mcp-")])
print("LITELLM", "litellm" in sys.modules)
"""

_HANGING_PLUGIN = """
import time
import pytest

@pytest.hookimpl(trylast=True)
def pytest_load_initial_conftests(early_config, parser, args):
    time.sleep(120)
"""


@pytest.fixture(scope="module")
def start_report():
    """Lines that a fresh process prints after django.setup()."""
    result = subprocess.run(
        [sys.executable, "-c", _START],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        check=True,
    )
    return result.stdout.splitlines()


@pytest.mark.guards(
    defect="a thread importing litellm during django.setup() blocked the start"
)
def test_no_thread_of_the_hub_runs_beside_the_start(start_report):
    # Arrange
    expected = "THREADS []"
    # Act
    lines = start_report
    # Assert
    assert expected in lines, lines


def test_starting_django_does_not_import_litellm(start_report):
    # Arrange
    expected = "LITELLM False"
    # Act
    lines = start_report
    # Assert
    assert expected in lines, lines


def test_a_pytest_process_that_hangs_while_starting_ends_with_its_stacks(
    tmp_path, monkeypatch
):
    # Arrange
    (tmp_path / "hanging_plugin.py").write_text(_HANGING_PLUGIN)
    monkeypatch.setenv(START_LIMIT_ENV, "2")
    monkeypatch.setenv("PYTHONPATH", f"{tmp_path}:{REPO_ROOT}")
    command = ["-m", "pytest", "-p", "hanging_plugin", "--collect-only", __file__]
    # Act
    result = subprocess.run(
        [sys.executable, *command],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=100,
    )
    # Assert
    # faulthandler reads the other threads' frames without the interpreter lock, so
    # it may crash after it has begun to print. The process has ended by then too.
    ended = result.returncode in (1, -signal.SIGSEGV)
    printed = "Timeout (0:00:02)!" in result.stderr
    assert (ended, printed) == (True, True), (result.returncode, result.stderr[-2000:])


# EOF
