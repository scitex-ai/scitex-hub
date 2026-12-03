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
import subprocess
import time

from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.workspace.console_app.models import WorkloadSession

from ..user_process_env import user_process_env
from ._access import ACTIVE, JupyterUnavailable, target_for
from ._settings import JupyterSettings, load_settings

logger = logging.getLogger(__name__)

SLURM_TIMEOUT = 10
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


def probe(service, cfg: JupyterSettings) -> bool:
    """True when Jupyter answers its status API with the service token."""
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


def _set_config(service, **values) -> None:
    service.config = {**(service.config or {}), **values}


def _finish(service, status: str, reason: str) -> None:
    from ..workload_sessions import close_workloads, mark_stopped_by_job

    service.status = status
    service.stopped_at = timezone.now()
    service.save(update_fields=["status", "stopped_at", "config"])
    job_id = (service.config or {}).get("slurm_job_id")
    if job_id:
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
    new = "starting"
    if state == "RUNNING" and cfg is not None and probe(service, cfg):
        new = "running"
        _set_config(service, healthy=True, checked_at=time.time())
    if new != service.status or new == "running":
        service.status = new
        service.save(update_fields=["status", "config"])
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


def stop_service(service, reason: str) -> None:
    """``scancel`` the job (if any), mark the row stopped, close its workload."""
    job_id = (service.config or {}).get("slurm_job_id")
    if job_id:
        cancel_job(job_id)
    _finish(service, "stopped", reason)
