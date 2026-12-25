"""Workspace-page actions on a user's computing environment (the allocation).

The environment is the per-user SLURM allocation that terminal shells attach
to (one sbatch job running the user's Apptainer instance under the user's own
compute uid). The Workspace page manages it without a terminal open:

* ``env_status``  -- ``stopped`` / ``starting`` / ``running`` (+ idle clock);
* ``env_start``   -- start (or resume) it in the background and answer at once;
* ``env_restart`` -- the same start on another image: stops the running one
                     first, only when it is not in use, else ``state: busy``
                     with ``busy`` saying why;
* ``env_stop``    -- stop it: the job is cancelled, nothing keeps billing, the
                     files stay (resume starts a fresh one);
* ``env_delete``  -- stop it and also cancel any job of this user the broker
                     lost track of (after a broker restart), so nothing stays
                     allocated.

``username`` always comes from the Django side, which takes it from the signed
in user; the broker socket is reachable only from inside the web container.
Error strings go back to the web side, which shows its own fixed wording and
logs these, so SLURM / host detail never reaches the page.
"""

from __future__ import annotations

import logging
import os
import threading
import time

from ._running_programs import running_programs
from .allocation import AllocationState
from .session import SessionState

logger = logging.getLogger(__name__)

#: username -> {"since": float, "error": str} for background starts.
_starts: dict[str, dict] = {}
_starts_lock = threading.Lock()

#: A Workspace started, attached to or running a tool within this time is in
#: use. A run in progress is stamped at least every 20 s
#: (``workspace_activity.heartbeat_seconds``), so two stamps may be lost.
UNUSED_SECONDS = 60.0
#: A terminal with input or output within this time is in use.
TERMINAL_UNUSED_SECONDS = 300.0


def _alloc_for(broker, username: str):
    with broker.lock:
        alloc_id = broker.alloc_index.get((username,))
        return broker.allocations.get(alloc_id) if alloc_id else None


def _shell_activity(broker, username: str) -> float:
    with broker.lock:
        ptys = [
            p
            for p in list(broker.shells.values()) + list(broker.sessions.values())
            if p.username == username
        ]
    return max((p.last_activity for p in ptys), default=0.0)


def _idle_limit_seconds() -> int:
    from django.conf import settings

    return int(settings.SPEND_CONTROLS["idle_stop_minutes"]) * 60


def handle_env_status(broker, msg: dict) -> dict:
    username = msg["username"]
    alloc = _alloc_for(broker, username)
    with _starts_lock:
        start = dict(_starts.get(username) or {})
    answer = {
        "status": "ok",
        "state": "stopped",
        "idle_stop_minutes": _idle_limit_seconds() // 60,
        "last_error": start.get("error", ""),
    }
    if alloc is not None and alloc.state == AllocationState.READY:
        last = max(alloc.started_at or 0.0, _shell_activity(broker, username))
        answer.update(
            state="running",
            started_at=alloc.started_at,
            idle_seconds=int(max(0.0, time.time() - last)),
            job_id=alloc.job_id or "",
        )
    elif (alloc is not None and alloc.state == AllocationState.STARTING) or (
        start and not start.get("error") and not start.get("done")
    ):
        # "resuming": the previous session is still being released; the
        # start submits once it is gone.
        waiting = alloc is not None and getattr(alloc, "resuming", False)
        answer["state"] = "resuming" if waiting else (start.get("phase") or "starting")
    elif not _shared_mode() and _shell_activity(broker, username):
        answer["state"] = "running"  # per-tab sessions (non-shared mode)
    return answer


def _shared_mode() -> bool:
    """The broker's mode flag (same variable as ``broker.SHARED_ALLOCATION``)."""
    flag = os.environ.get("SCITEX_HUB_SLURM_SHARED_ALLOCATION", "")
    return flag.lower() in ("true", "1", "yes")


def _close_legacy_sessions(broker, username: str) -> int:
    """Close the per-tab sessions of ``username`` (legacy, non-shared mode)."""
    with broker.lock:
        mine = [s for s in broker.sessions.values() if s.username == username]
        for s in mine:
            broker.sessions.pop(s.pty_id, None)
        broker.session_index = {
            k: v for k, v in broker.session_index.items() if k[0] != username
        }
    from ._start_intent import tell_stopped

    tell_stopped(broker, mine)
    for s in mine:
        try:
            s.close()
        except Exception:
            logger.exception("closing a terminal session failed")
    return len(mine)


def handle_env_start(broker, msg: dict) -> dict:
    """Start the allocation in a thread; answer ``starting`` immediately."""
    from ._handlers_shared import ensure_allocation

    if not _shared_mode():
        # Per-tab sessions have no environment to start without a terminal;
        # starting one here would be a second, unused allocation.
        return {
            "status": "error",
            "error": "SCITEX_HUB_SLURM_SHARED_ALLOCATION is off on this server",
        }
    username = msg["username"]
    alloc = _alloc_for(broker, username)
    if alloc is not None and alloc.state == AllocationState.READY:
        return {"status": "ok", "state": "running"}
    with _starts_lock:
        current = _starts.get(username)
        if current and not current.get("error") and not current.get("done"):
            return {"status": "ok", "state": current.get("phase") or "starting"}
        entry = {"since": time.time(), "error": "", "done": False}
        _starts[username] = entry

    def _resuming():
        with _starts_lock:
            entry["phase"] = "resuming"

    def _run():
        try:
            _, error = ensure_allocation(broker, msg, None, on_wait=_resuming)
        except Exception as exc:  # never let the thread die silently
            logger.exception("Workspace start failed")
            error = {"error": f"Startup error: {exc}"}
        with _starts_lock:
            entry["phase"] = ""
            entry["done"] = True
            entry["error"] = (error or {}).get("error", "") if error else ""
            if _starts.get(username) is not entry:
                return  # stopped meanwhile: that answer stands
        if error:
            logger.warning("Workspace start for a user failed: %s", error)

    threading.Thread(target=_run, daemon=True, name="env-start").start()
    return {"status": "ok", "state": "starting"}


def terminal_in_use(ptys) -> bool:
    """Whether one of *ptys* has a page or SSH login connected, or had input
    or output within :data:`TERMINAL_UNUSED_SECONDS`. One left at its prompt
    is not in use; what still runs in it, :mod:`._running_programs` sees."""
    recent = time.time() - TERMINAL_UNUSED_SECONDS
    return any(
        p.state != SessionState.DEAD
        and (p.client_socket is not None or p.last_activity > recent)
        for p in ptys
    )


def _in_use(broker, username: str, alloc) -> dict:
    """``{"busy": <why>}`` when *alloc* may not be stopped for another image,
    ``{"busy": ""}`` when it may.

    ``starting``; ``terminal`` (:func:`terminal_in_use`); ``run``: started,
    attached to, detached from or used by a run of the Hub within
    :data:`UNUSED_SECONDS`; ``job``: a compute job of the user is queued or
    running; ``program``: anything but a shell at its prompt runs in it, with
    ``programs`` naming it; ``unchecked``: that could not be read.
    """
    from apps.workspace.console_app.models import WorkloadSession

    from ..workspace_activity import last_activity

    if alloc.state != AllocationState.READY:
        return {"busy": "starting"}
    with broker.lock:
        ptys = [*broker.shells.values(), *broker.sessions.values()]
    if terminal_in_use([p for p in ptys if p.username == username]):
        return {"busy": "terminal"}
    used = max(alloc.started_at or 0.0, alloc.attached_at, last_activity(username))
    if time.time() - used < UNUSED_SECONDS:
        return {"busy": "run"}
    jobs = WorkloadSession.objects.filter(
        user__username=username,
        workload=WorkloadSession.WORKLOAD_JOB,
        stopped_at__isnull=True,
    )
    if jobs.exists():
        return {"busy": "job"}
    programs = running_programs(alloc)  # last: a job step, seconds
    if programs is None:
        return {"busy": "unchecked"}
    return {"busy": "program" if programs else "", "programs": sorted(set(programs))}


def handle_env_restart(broker, msg: dict) -> dict:
    """Start the environment on the image of ``msg``, replacing an unused one.

    The image is checked before anything stops. An environment in use
    (:func:`_in_use`) is left alone: ``{"state": "busy", "busy": <why>}``.
    """
    from django.db import close_old_connections

    from ..workspace_image import ImageRefused, admit
    from ._handlers_shared import handle_stop_allocation

    username = msg["username"]
    alloc = _alloc_for(broker, username)
    if alloc is None or not _shared_mode():
        return handle_env_start(broker, msg)
    close_old_connections()
    try:
        admit(username, msg.get("container_path", ""))
        use = _in_use(broker, username, alloc)
        if not use["busy"]:
            stopped = handle_stop_allocation(
                broker, {"username": username}, reason="completed", unless_terminal=True
            )
            use = {"busy": "terminal" if stopped["status"] == "busy" else ""}
    except ImageRefused as exc:
        return {"status": "error", "error": str(exc)}
    finally:
        close_old_connections()
    if use["busy"]:
        return {"status": "ok", "state": "busy", **use}
    logger.info("Workspace of %s stopped to start on another image", username)
    return handle_env_start(broker, msg)


def _cancel_lost_jobs(username: str) -> int:
    """Cancel this user's terminal jobs the broker does not hold (squeue)."""
    from . import _retiring
    from .slurm_health import find_existing_jobs

    cancelled = 0
    for job_id in find_existing_jobs(username):
        _retiring.cancel_soon(username, job_id)  # a later start waits it out
        cancelled += 1
    return cancelled


def handle_env_stop(broker, msg: dict) -> dict:
    from ._handlers_shared import handle_stop_allocation

    username = msg["username"]
    with _starts_lock:
        _starts.pop(username, None)
    stopped = handle_stop_allocation(broker, {"username": username})
    lost = _cancel_lost_jobs(username)
    tabs = _close_legacy_sessions(broker, username)
    return {
        "status": "ok",
        "state": "stopped",
        "stopped": stopped.get("status") == "ok" or lost > 0 or tabs > 0,
    }


def handle_env_delete(broker, msg: dict) -> dict:
    answer = handle_env_stop(broker, msg)
    answer["deleted"] = True
    return answer


HANDLERS = {
    "env_status": handle_env_status,
    "env_start": handle_env_start,
    "env_restart": handle_env_restart,
    "env_stop": handle_env_stop,
    "env_delete": handle_env_delete,
}

# EOF
