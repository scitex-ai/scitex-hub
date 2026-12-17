"""Jobs on their way out, so a start right after a stop resumes cleanly.

A cancelled allocation is not gone when ``scancel`` returns. SLURM first
signals the job, waits for its processes and steps to end, and only then
frees the node; on a busy or slow controller this takes minutes, and
squeue/sbatch answer slowly meanwhile. A start (resume) during that window
must neither attach to the dying job nor submit a second one beside it.

So every job the broker cancels is *retiring* until SLURM no longer lists it.
:func:`settle` is the start path's first step: it waits while any job of the
user is retiring or completing (re-sending the cancel to one that still runs,
in case the first ``scancel`` reply was lost) and returns the jobs that are
still live and may be attached to. A controller that does not answer is
"unknown", never "gone".
"""

from __future__ import annotations

import logging
import subprocess
import threading
import time
from typing import Callable, Optional

from .slurm_health import terminal_job_name

logger = logging.getLogger(__name__)

#: Longest wait for a previous session to be released before a start gives up.
SETTLE_TIMEOUT = 420  # seconds
SETTLE_POLL = 3.0  # seconds between squeue polls
RECANCEL_EVERY = 30.0  # seconds between repeated cancels of a retiring job
SQUEUE_TIMEOUT = 15  # seconds; a slow controller answers late, not never
UNBOUND_SWEEP_SECONDS = 60  # after a lost sbatch reply, look this long

#: States of a job SLURM is still releasing.
LEAVING_STATES = frozenset({"COMPLETING", "SIGNALING", "STAGE_OUT"})

_retiring: dict[str, set[str]] = {}
_lock = threading.Lock()


def retire(username: str, job_id: str) -> None:
    """Remember that ``job_id`` of ``username`` is being cancelled."""
    if not username or not job_id:
        return
    with _lock:
        _retiring.setdefault(username, set()).add(str(job_id))


def retiring(username: str) -> set[str]:
    with _lock:
        return set(_retiring.get(username, ()))


def _forget(username: str, job_ids: set[str]) -> None:
    with _lock:
        left = _retiring.get(username, set()) - job_ids
        if left:
            _retiring[username] = left
        else:
            _retiring.pop(username, None)


def cancel(username: str, job_id: str) -> None:
    """Cancel ``job_id`` and mark it retiring (whatever scancel answers)."""
    retire(username, job_id)
    try:
        subprocess.run(["scancel", str(job_id)], capture_output=True, timeout=10)
    except Exception as exc:  # slow controller: settle() cancels again
        logger.warning("scancel %s did not answer: %s", job_id, exc)


def cancel_soon(username: str, job_id: str) -> None:
    """Mark ``job_id`` retiring now and send ``scancel`` in the background.

    For Stop and Delete, which answer the page: a slow controller takes up
    to 10 s per ``scancel``, and two of them made the page's request time out
    ("service not available") although the workspace was stopped. Retiring
    first is what keeps a start meanwhile from attaching to the job; settle()
    cancels again if this ``scancel`` is lost."""
    retire(username, job_id)
    threading.Thread(
        target=cancel_until_gone, args=(username, job_id), daemon=True, name="scancel"
    ).start()


def cancel_until_gone(
    username: str,
    job_id: str,
    *,
    timeout: float = SETTLE_TIMEOUT,
    poll: float = SETTLE_POLL,
    recancel_every: float = RECANCEL_EVERY,
) -> bool:
    """Cancel ``job_id`` and keep cancelling until SLURM no longer runs it.

    A ``scancel`` that times out on a busy controller may never have reached
    it. Without a later start (whose settle() cancels again) the job would
    keep its node, and bill, until its time limit. Returns True once squeue
    no longer runs the job; after ``timeout`` it logs an ERROR (mailed to the
    admins) and returns False."""
    retire(username, job_id)
    deadline = time.monotonic() + timeout
    last_cancel = None
    while True:
        now = time.monotonic()
        if last_cancel is None or now - last_cancel >= recancel_every:
            last_cancel = now
            cancel(username, job_id)
        if job_has_ended(job_id):
            return True
        if time.monotonic() >= deadline:
            logger.error(
                "Workspace job %s still runs %.0f s after it was cancelled; "
                "cancel it by hand (scancel %s)",
                job_id,
                timeout,
                job_id,
            )
            return False
        time.sleep(poll)


def held_jobs(username: str) -> Optional[list[tuple[str, str]]]:
    """``[(job_id, state)]`` SLURM holds for ``username``'s terminal, or
    ``None`` when the controller did not answer."""
    name = terminal_job_name(username)
    try:
        result = subprocess.run(
            ["squeue", "--noheader", f"--name={name}", "--format=%i %j %T"],
            capture_output=True,
            text=True,
            timeout=SQUEUE_TIMEOUT,
        )
    except FileNotFoundError:
        return []  # no scheduler on this host: it holds nothing
    except Exception as exc:
        logger.warning("squeue for %s did not answer: %s", name, exc)
        return None
    if result.returncode != 0:
        logger.warning("squeue for %s failed: %s", name, result.stderr.strip())
        return None
    jobs = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[1] == name:
            jobs.append((parts[0], parts[2]))
    return jobs


def job_has_ended(job_id: Optional[str]) -> bool:
    """True only when squeue answered and no longer runs ``job_id``; an
    unanswered query on a busy controller is not an ending."""
    if not job_id:
        return True
    try:
        result = subprocess.run(
            ["squeue", "--job", str(job_id), "--noheader", "--format=%T"],
            capture_output=True,
            text=True,
            timeout=SQUEUE_TIMEOUT,
        )
    except Exception:
        return False
    if result.returncode != 0:
        return "Invalid job id" in result.stderr
    return result.stdout.strip() not in ("RUNNING", "PENDING", "CONFIGURING")


def sweep_unbound(
    username: str, *, seconds: float = UNBOUND_SWEEP_SECONDS
) -> list[str]:
    """After a lost sbatch reply: for ``seconds``, cancel every terminal job
    of ``username`` that appears and is not already retiring (SLURM may
    accept a submission after the client gave up). Returns what it cancelled."""
    cancelled: list[str] = []
    deadline = time.monotonic() + seconds
    while True:
        for job_id, _state in held_jobs(username) or ():
            if job_id not in retiring(username):
                cancel(username, job_id)
                cancelled.append(job_id)
        if time.monotonic() >= deadline:
            return cancelled
        time.sleep(SETTLE_POLL)


def settle(
    username: str,
    *,
    timeout: float = SETTLE_TIMEOUT,
    on_wait: Optional[Callable[[], None]] = None,
    keep_waiting: Optional[Callable[[], bool]] = None,
) -> tuple[Optional[list[str]], str]:
    """Wait until no job of ``username`` is retiring or completing.

    Returns ``(live_job_ids, "")`` -- the user's jobs that are pending or
    running and were not cancelled by us -- or ``(None, reason)`` when the
    previous session was not released in time, the controller never
    answered, or ``keep_waiting()`` turned false (the start was withdrawn).
    ``on_wait`` is called once, the first time the start has to wait.
    """
    deadline = time.monotonic() + timeout
    waited = False
    last_cancel: dict[str, float] = {}
    while True:
        jobs = held_jobs(username)
        if jobs is not None:
            mine = retiring(username)
            listed = {job_id for job_id, _ in jobs}
            _forget(username, mine - listed)  # released
            leaving = [
                (job_id, state)
                for job_id, state in jobs
                if job_id in mine or state in LEAVING_STATES
            ]
            if not leaving:
                return [job_id for job_id, _ in jobs], ""
            now = time.monotonic()
            for job_id, state in leaving:
                if state in LEAVING_STATES:
                    continue
                # Still pending/running although cancelled: the first cancel
                # may not have reached a busy controller. Cancelling twice is
                # harmless; a job left running would bill and block the start.
                if now - last_cancel.get(job_id, 0.0) >= RECANCEL_EVERY:
                    last_cancel[job_id] = now
                    cancel(username, job_id)
        if keep_waiting is not None and not keep_waiting():
            return None, "Start withdrawn while the previous session was ending"
        if time.monotonic() >= deadline:
            return None, (
                "The previous session is still shutting down"
                if jobs is not None
                else "The scheduler did not answer in time"
            )
        if not waited:
            waited = True
            if on_wait is not None:
                on_wait()
        time.sleep(SETTLE_POLL)


__all__ = [
    "LEAVING_STATES",
    "SETTLE_TIMEOUT",
    "cancel",
    "cancel_soon",
    "cancel_until_gone",
    "held_jobs",
    "job_has_ended",
    "retire",
    "retiring",
    "settle",
    "sweep_unbound",
]
