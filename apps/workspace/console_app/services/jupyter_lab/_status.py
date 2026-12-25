"""Honest status for project services, and stopping them.

A JupyterLab is ``running`` ONLY when SLURM reports its job RUNNING **and**
Jupyter answers ``GET <base_url>api/status`` with the service token (200
within ``PROBE_TIMEOUT``). Otherwise:

* job PENDING/CONFIGURING/..., or RUNNING but not answering yet -> ``starting``
* job gone or in an end state -> ``stopped`` if it was ever healthy, else
  ``error``; the workload row is closed.
* SLURM could not be asked (controller down) -> ``starting``; nothing closed.

A row from before the SLURM launcher (no ``slurm_job_id``: a nested-Apptainer
process that no longer exists) is closed as ``stopped``.
"""

from __future__ import annotations

import http.client
import logging
import re
import socket
import subprocess
import time

from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.workspace.console_app.models import WorkloadSession

from ..user_process_env import user_process_env
from ._access import ACTIVE, JupyterUnavailable, target_for
from ._isolation import is_isolated_row
from ._row import update_service
from ._safe_socket import open_session_socket
from ._settings import JupyterSettings, load_settings

logger = logging.getLogger(__name__)

SLURM_TIMEOUT = 10
_SOCKET_PATH_RE = re.compile(r"\A/[A-Za-z0-9._/-]{1,300}/run/jupyter\.sock\Z")
GONE = "GONE"
#: squeue states after which the job will never serve again.
ENDED = frozenset(
    {
        "BOOT_FAIL",
        "CANCELLED",
        "COMPLETED",
        "COMPLETING",
        "DEADLINE",
        "FAILED",
        "NODE_FAIL",
        "OUT_OF_MEMORY",
        "PREEMPTED",
        "SPECIAL_EXIT",
        "STOPPED",
        "TIMEOUT",
    }
)
StopReason = WorkloadSession.StopReason


def squeue_state(job_id: str) -> str | None:
    """The job's SLURM state, ``GONE`` when SLURM no longer knows it, or
    ``None`` when SLURM could not be asked."""
    try:
        result = subprocess.run(
            ["squeue", "--job", str(job_id), "--noheader", "--format=%T"],
            capture_output=True,
            text=True,
            timeout=SLURM_TIMEOUT,
            env=user_process_env(),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("squeue for job %s failed: %s", job_id, exc)
        return None
    if result.returncode != 0:
        if "invalid job id" in (result.stderr or "").lower():
            return GONE
        logger.warning("squeue for job %s: %s", job_id, result.stderr.strip())
        return None
    lines = [ln.strip() for ln in result.stdout.splitlines() if ln.strip()]
    return lines[0].upper() if lines else GONE


class _UnixHTTPConnection(http.client.HTTPConnection):
    """HTTP over the session's own socket; never follows a planted symlink (review H1)."""

    def __init__(self, path: str, uid: int, timeout: float):
        super().__init__("localhost", timeout=timeout)
        self._path = path
        self._uid = uid

    def connect(self):
        self.sock = open_session_socket(self._path, self._uid, timeout=self.timeout)


def _probe_isolated(service, cfg: JupyterSettings) -> bool:
    """Isolated rows: Jupyter listens on a Unix socket in its session dir."""
    config = service.config or {}
    path, token = config.get("socket_path"), config.get("token")
    if not isinstance(path, str) or not _SOCKET_PATH_RE.match(path):
        return False
    if not isinstance(token, str) or len(token) < 32:
        return False
    uid = config.get("uid")
    if not isinstance(uid, int) or isinstance(uid, bool):
        return False
    conn = _UnixHTTPConnection(path, uid, cfg.probe_timeout)
    try:
        conn.request("GET", "/api/status", headers={"Authorization": f"token {token}"})
        response = conn.getresponse()
        response.read(4096)
        return response.status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def squeue_uid(job_id: str) -> int | None:
    """The numeric uid SLURM runs the job as, or None if it cannot be read."""
    try:
        result = subprocess.run(
            ["squeue", "--job", str(job_id), "--noheader", "--format=%U"],
            capture_output=True,
            text=True,
            timeout=SLURM_TIMEOUT,
            env=user_process_env(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    value = result.stdout.strip()
    return int(value) if result.returncode == 0 and value.isdigit() else None


def probe(service, cfg: JupyterSettings) -> bool:
    """True when Jupyter answers its status API with the service token."""
    # Sessions started by the helper listen on a Unix socket in their
    # session dir; only those rows carry socket_path.
    if (service.config or {}).get("socket_path"):
        return _probe_isolated(service, cfg)
    try:
        target = target_for(service, cfg)
    except JupyterUnavailable as exc:
        logger.warning("JupyterLab %s not probed: %s", service.service_id, exc)
        return False
    conn = http.client.HTTPConnection(
        target.host, target.port, timeout=cfg.probe_timeout
    )
    try:
        conn.request(
            "GET",
            target.base_url + "api/status",
            headers={"Authorization": f"token {target.token}"},
        )
        response = conn.getresponse()
        response.read(4096)
        return response.status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


STOPPING = "stopping"
# Rows that are not final yet: a stale caller never overwrites a final row.
LIVE = (*ACTIVE, STOPPING)


# How long a new isolated row may lack its job id: the helper's submit runs
# squeue and sbatch (each up to 20 s) plus account and project setup.
SUBMIT_GRACE_SECONDS = 300


def _submit_in_flight(service) -> bool:
    started = getattr(service, "started_at", None)
    return (
        started is not None
        and (timezone.now() - started).total_seconds() < SUBMIT_GRACE_SECONDS
    )


def _finish(service, status: str, reason: str, **config) -> None:
    from ..workload_sessions import (
        close_workloads,
        mark_our_fault,
        mark_stopped_by_job,
    )

    if not update_service(service, status=status, stopped_at=timezone.now(),
                          config=config or None, status_in=LIVE):  # fmt: skip
        return  # someone else already finished it (and closed its workloads)
    job_id = (service.config or {}).get("slurm_job_id")
    if job_id:
        if status == "error":
            # It ended before it answered once: the user had nothing of it.
            mark_our_fault(job_id)
        mark_stopped_by_job(job_id, reason=reason)
    else:
        # Rows from the pre-SLURM launcher were keyed by service_id.
        close_workloads(
            service.user,
            workload=WorkloadSession.WORKLOAD_SERVICE,
            reason=reason,
            scheduler_job_id=str(service.service_id),
        )


def refresh_status(service, cfg: JupyterSettings | None = None, *, max_age: int = 0):
    """Re-derive ``service.status`` from SLURM and a health probe; save it.

    ``max_age`` > 0 skips the check for a ``running`` row checked within that
    many seconds (the proxy uses this so a page load does not run squeue for
    every asset). Returns the (possibly updated) status.
    """
    if service.status not in ACTIVE:
        return service.status
    config = service.config or {}
    if max_age and service.status == "running":
        if time.time() - float(config.get("checked_at") or 0) < max_age:
            return service.status
    job_id = config.get("slurm_job_id")
    if not job_id and is_isolated_row(service) and _submit_in_flight(service):
        # The launcher has not recorded the job id yet (sbatch can take
        # seconds). Finishing the row now would leave the job it is about to
        # record untracked (re-review 2, R1).
        return service.status
    if not job_id:
        _finish(service, "stopped", StopReason.LOST)
        return service.status
    if cfg is None:
        try:
            cfg = load_settings()
        except ValidationError:
            cfg = None
    state = squeue_state(job_id)
    if state == GONE or state in ENDED:
        healthy = bool(config.get("healthy"))
        reason = StopReason.EXPIRED if state == "TIMEOUT" else StopReason.COMPLETED
        _finish(service, "stopped" if healthy else "error", reason)
        return service.status
    if state == "RUNNING" and is_isolated_row(service):
        # Defence in depth: the job must run as the uid this row was started for.
        uid = squeue_uid(job_id)
        if uid is not None and uid != config.get("uid"):
            logger.error(
                "JupyterLab %s job %s runs as uid %s, expected %s: cancelling",
                service.service_id, job_id, uid, config.get("uid"),
            )  # fmt: skip
            if _cancel(service):
                _finish(service, "error", StopReason.LOST)
            else:
                _mark_stopping(service)
            return service.status
    if state == "RUNNING" and cfg is not None and probe(service, cfg):
        # Merge only our keys into the row's current config (review N1), and
        # only while the row is still active.
        update_service(service, status="running", status_in=ACTIVE,
                       config={"healthy": True, "checked_at": time.time()})  # fmt: skip
    elif service.status != "starting":
        update_service(service, status="starting", status_in=ACTIVE)
    return service.status


def cancel_job(job_id: str) -> bool:
    try:
        result = subprocess.run(
            ["scancel", str(job_id)],
            capture_output=True,
            text=True,
            timeout=SLURM_TIMEOUT,
            env=user_process_env(),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.error("scancel %s failed: %s", job_id, exc)
        return False
    if result.returncode != 0:
        logger.error("scancel %s: %s", job_id, result.stderr.strip())
    return result.returncode == 0


def _cancel(service) -> bool:
    """Cancel the row's job; return True only when the cancel is confirmed.

    Isolated rows go through the helper with a bare client: revocation must
    not depend on the start-time checks (notebook domain, hand-off key,
    image health), which belong to start only (review M1). The hub uid
    cannot scancel another uid's job, so the helper is the only path.
    ``unknown_session`` means the helper has nothing to cancel: confirmed.
    """
    if is_isolated_row(service):
        from ._helper_client import HelperClient, HelperError
        from ._isolated import _helper_socket

        try:
            HelperClient(_helper_socket()).cancel(str(service.service_id))
            return True
        except HelperError as exc:
            if exc.code == "unknown_session":
                return True
            logger.critical(
                "JupyterLab %s: cancel NOT confirmed (%s); job may still run, will retry",
                service.service_id, exc.code,
            )  # fmt: skip
            return False
        except ValidationError as exc:  # helper socket not configured
            logger.critical(
                "JupyterLab %s: cancel NOT confirmed (%s); job may still run, will retry",
                service.service_id, exc.messages[0],
            )  # fmt: skip
            return False
    job_id = (service.config or {}).get("slurm_job_id")
    if job_id:
        return cancel_job(job_id)
    return True


def _mark_stopping(service) -> None:
    """Revoked but not confirmed: the row leaves ACTIVE (the gateway refuses it)
    and stays visible to :func:`retry_pending_cancels`."""
    update_service(service, status=STOPPING, status_in=LIVE)


def stop_service(service, reason: str) -> bool:
    """Cancel the job; mark the row stopped only when the cancel is confirmed.

    Otherwise the row becomes ``stopping`` and is retried (review M1).
    Returns True when stopped.
    """
    if _cancel(service):
        _finish(service, "stopped", reason, stop_reason=reason)
        return True
    update_service(
        service, status=STOPPING, config={"stop_reason": reason}, status_in=LIVE
    )
    return False


def retry_pending_cancels() -> int:
    """Re-cancel every ``stopping`` row; return how many are now stopped.

    Called from the periodic service cleanup. A cancel that still cannot be
    confirmed logs CRITICAL again on every pass (the alarm).
    """
    from apps.workspace.console_app.models import ProjectService

    done = 0
    for service in ProjectService.objects.filter(status=STOPPING):
        if _cancel(service):
            reason = (service.config or {}).get("stop_reason") or StopReason.USER
            _finish(service, "stopped", reason)
            done += 1
    return done
