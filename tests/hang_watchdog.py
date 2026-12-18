"""Hang watchdog for pytest processes (controller and xdist workers).

A pytest-xdist process that never exits holds the whole job until the
workflow's timeout-minutes and leaves no trace of WHERE it hung: the
controller's stdout is a block-buffered pipe, so the log's last lines were
only flushed when the runner cancelled the job (2026-12-05: every test done by
minute 13, job cancelled at minute 90; card
hub-ci-audit-test-70min-timeout-20261206).

``start_hang_watchdog`` turns that into a fast, diagnosable failure. Once the
process has lived longer than any honest run, a daemon thread prints the live
threads, the child processes and every thread's stack to stderr, then exits
the process with status 70 (EX_SOFTWARE) -- never a pass.

Opt-in through ``SCITEX_HUB_TEST_WATCHDOG_SECONDS`` (set by the pytest-matrix
workflow): a serial local run of the whole suite legitimately takes hours, so
there is no safe default limit.

The dump goes to a file under ``SCITEX_HUB_TEST_WATCHDOG_DIR`` FIRST, then to
stderr from a helper thread that is given a few seconds at most. A process
stuck writing to a pipe nobody drains would block on stderr as well, and the
exit must still happen; the workflow prints the files in a later step.
"""

import faulthandler
import os
import sys
import threading
import time
from pathlib import Path

WATCHDOG_ENV = "SCITEX_HUB_TEST_WATCHDOG_SECONDS"
WATCHDOG_DIR_ENV = "SCITEX_HUB_TEST_WATCHDOG_DIR"
WATCHDOG_EXIT_STATUS = 70
# The controller waits a little longer than its workers so they dump first.
CONTROLLER_GRACE_SECONDS = 120
# How long the stderr copy of the dump may take before the process exits anyway.
STDERR_DUMP_SECONDS = 10


def child_processes(pid):
    """(pid, cmdline) of the direct children of ``pid``, read from /proc."""
    children = []
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            # comm (field 2) may contain spaces or ")"; ppid follows the last ")".
            fields = stat.read_text().rsplit(")", 1)[1].split()
            if int(fields[1]) != pid:
                continue
            cmdline = (stat.parent / "cmdline").read_bytes().replace(b"\0", b" ")
            children.append((int(stat.parent.name), cmdline.decode(errors="replace")))
        except (OSError, IndexError, ValueError):
            continue
    return children


def dump_hang_diagnostics(stream, role, seconds):
    """Write threads, children and all stacks of this process to ``stream``."""
    pid = os.getpid()
    stream.write(
        f"\n=== hang watchdog: pytest {role} (pid {pid}) still alive after "
        f"{seconds:.0f} s; dumping state and exiting {WATCHDOG_EXIT_STATUS} ===\n"
    )
    for thread in threading.enumerate():
        stream.write(
            f"  thread {thread.name!r} ident={thread.ident} daemon={thread.daemon}\n"
        )
    for child_pid, cmdline in child_processes(pid):
        stream.write(f"  child pid={child_pid}: {cmdline[:300]}\n")
    stream.flush()
    faulthandler.dump_traceback(file=stream, all_threads=True)
    stream.write(f"=== end hang watchdog dump ({role}) ===\n")
    stream.flush()


def start_hang_watchdog(environ=os.environ):
    """Arm the watchdog if ``SCITEX_HUB_TEST_WATCHDOG_SECONDS`` > 0.

    Returns the daemon thread, or None when disarmed.
    """
    seconds = float(environ.get(WATCHDOG_ENV) or 0)
    if seconds <= 0:
        return None
    role = environ.get("PYTEST_XDIST_WORKER")
    if role is None:
        role = "controller"
        seconds += CONTROLLER_GRACE_SECONDS

    dump_dir = environ.get(WATCHDOG_DIR_ENV)

    def _watch():
        time.sleep(seconds)
        try:
            if dump_dir:
                Path(dump_dir).mkdir(parents=True, exist_ok=True)
                path = Path(dump_dir) / f"hang-{role}-{os.getpid()}.txt"
                with open(path, "w") as stream:
                    dump_hang_diagnostics(stream, role, seconds)
            to_stderr = threading.Thread(
                target=dump_hang_diagnostics,
                args=(sys.__stderr__, role, seconds),
                daemon=True,
            )
            to_stderr.start()
            to_stderr.join(STDERR_DUMP_SECONDS)
        finally:
            os._exit(WATCHDOG_EXIT_STATUS)

    thread = threading.Thread(target=_watch, name="hub-test-hang-watchdog", daemon=True)
    thread.start()
    return thread
