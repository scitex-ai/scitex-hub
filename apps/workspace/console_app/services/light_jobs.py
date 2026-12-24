"""Light compute jobs for the API: the hub's implementation of scitex-hpc's job port.

scitex-hpc declares the operations (``compute.jobs.*``) and the port
(:mod:`scitex_hpc.compute_port`); the hub resolves it through the setting
``SCITEX_COMPUTE_RUNNER = "apps.workspace.console_app.services.light_jobs.HubLightJobRunner"``.

A job runs ONLY through the isolated platform's root helper (the one that
runs JupyterLab): ``sbatch --uid=<the caller's compute uid> --gid=<project
group>`` with a fixed script, inside host Apptainer
``--containall --no-home --cleanenv --net --network none``, with SLURM's
CPU, memory and time limits and the helper's own caps. The hub never runs
user code and has no fallback: every missing piece refuses (503).

Records are :class:`WorkloadSession` rows (``workload=job``, label
``light-job``), so the existing usage accounting bills them (allocation x
wall time) and the API meter attributes the call to the key.
"""

from __future__ import annotations

import os
import re
import stat
import uuid
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone
from scitex_hpc.compute_port import (
    InsufficientCredit,  # noqa: F401  (part of the port; the SDK admission raises it)
    InvalidJob,
    QuotaExceeded,
    RunnerUnavailable,
)

from apps.workspace.console_app.models import ProjectService, WorkloadSession

from .jupyter_lab._access import ACTIVE as SERVICE_ACTIVE
from .jupyter_lab._helper_client import HelperClient, HelperError

StopReason = WorkloadSession.StopReason

LABEL = "light-job"
PREFIX = "SCITEX_HUB_LIGHT_JOBS_"
DEFAULTS = {"ENABLED": "", "MAX_CPUS": "2", "MAX_MEM_GB": "4", "MAX_TIME_MIN": "30"}
_SOCKET_RE = re.compile(r"\A/[A-Za-z0-9._/-]{1,200}\Z")
_ACTIVE_STATES = ("queued", "running")
#: helper ``job_status`` state -> API status (exit code decides ``completed``).
_STATES = {
    "pending": "queued",
    "running": "running",
    "failed": "failed",
    "out_of_memory": "failed",
    "cancelled": "cancelled",
    "timeout": "timeout",
}
_STOP_REASONS = {
    "succeeded": StopReason.COMPLETED,
    "failed": StopReason.COMPLETED,
    "cancelled": StopReason.USER,
    "timeout": StopReason.EXPIRED,
}
#: SLURM states (helper ``scheduler_state``) of a job that our side ended.
_OUR_FAULTS = {"NODE_FAIL", "BOOT_FAIL", "PREEMPTED", "REVOKED"}
#: Helper refusals (jobs.py / protocol.py codes) that mean "too much right
#: now" (429) and "this job is not acceptable" (400); anything else is 503.
_BUSY = {"capacity_reached", "per_uid_limit"}
_INVALID = {"resources_over_cap", "time_over_cap", "bad_code", "bad_field", "too_large"}
#: A row still not terminal this long after its time limit has been lost.
LOST_GRACE = timedelta(minutes=10)
#: A list page refreshes at most this many active rows (one helper call each).
MAX_REFRESH_PER_PAGE = 20


def _setting(name: str) -> str:
    key = PREFIX + name
    value = getattr(settings, key, None)
    if value is None:
        value = os.environ.get(key, DEFAULTS.get(name, ""))
    return str(value).strip()


def _int_setting(name: str) -> int:
    try:
        return int(_setting(name))
    except ValueError:
        raise RunnerUnavailable(f"{PREFIX}{name} is not an integer") from None


def _helper_socket() -> str:
    from .jupyter_lab._settings import _raw

    path = _raw("HELPER_SOCKET")
    if not path or not _SOCKET_RE.match(path):
        raise RunnerUnavailable("Compute jobs are not available on this server")
    return path


def _sessions_root() -> Path:
    raw = _setting("SESSIONS_ROOT")
    if not raw.startswith("/") or not _SOCKET_RE.match(raw):
        raise RunnerUnavailable("Job logs are not available on this server")
    return Path(raw)


class HubLightJobRunner:
    """``scitex_hpc.compute_port.JobRunner`` over the isolated helper."""

    def __init__(self, client: HelperClient | None = None):
        self._given = client

    # -- availability (fail closed) -----------------------------------------

    def _plain_client(self) -> HelperClient:
        """The helper client without a health check (status and cancel)."""
        if _setting("ENABLED").lower() not in ("1", "true", "yes", "on"):
            raise RunnerUnavailable("Compute jobs are not enabled on this server")
        return self._given or HelperClient(_helper_socket())

    def _client(self) -> HelperClient:
        """The helper client for a submit: the image must pass its checksum."""
        client = self._plain_client()
        try:
            health = client.health()
        except HelperError as exc:
            raise RunnerUnavailable(
                f"The isolated compute platform is not available ({exc.code})"
            ) from None
        if health.get("sif_verified") is not True:
            raise RunnerUnavailable("The compute image failed its checksum")
        return client

    # -- lookups --------------------------------------------------------------

    @staticmethod
    def _hub_project(caller, project):
        from apps.infra.project_app.services.project_scope import (
            find_accessible_project,
        )

        found = find_accessible_project(caller.user, project.id)
        if found is None:
            raise InvalidJob("Project not available")
        return found

    def _rows(self, caller, hub_project):
        return WorkloadSession.objects.filter(
            user=caller.user,
            project=hub_project,
            workload=WorkloadSession.WORKLOAD_JOB,
            label=LABEL,
        )

    def _row(self, caller, project, job_id):
        try:
            session_id = uuid.UUID(str(job_id))
        except ValueError:
            return None
        hub_project = self._hub_project(caller, project)
        return self._rows(caller, hub_project).filter(session_id=session_id).first()

    # -- port -----------------------------------------------------------------

    def submit(
        self,
        *,
        caller,
        project,
        request,
        code,
        cpus,
        memory_gb,
        time_limit_minutes,
        project_access,
    ):
        from apps.infra.spend_app.services.gate import Refused, require_job

        from .compute_identity import get_or_allocate_compute_identity
        from .jupyter_lab._isolated import project_gid, session_mode
        from .slurm.tags import SlurmTags
        from .workload_sessions import abandon_workload, begin_workload, bind_job

        client = self._client()
        caps = {
            "cpus": (cpus, _int_setting("MAX_CPUS")),
            "memory_gb": (memory_gb, _int_setting("MAX_MEM_GB")),
            "time_limit_minutes": (time_limit_minutes, _int_setting("MAX_TIME_MIN")),
        }
        for name, (value, ceiling) in caps.items():
            if not 1 <= value <= ceiling:
                raise InvalidJob(f"{name} must be between 1 and {ceiling}")
        user = caller.user
        hub_project = self._hub_project(caller, project)
        try:
            mode = session_mode(user, hub_project)
        except ValidationError:
            raise InvalidJob("Not a member of this project") from None
        if project_access == "rw" and mode != "rw":
            raise InvalidJob("This project is read-only for you; use project_access=ro")
        try:
            require_job(
                user,
                cpus=cpus,
                memory_gb=memory_gb,
                time_limit_seconds=time_limit_minutes * 60,
                partition=None,  # the helper's config picks it, not the user
            )
        except Refused as exc:
            raise QuotaExceeded(exc.message) from None
        try:
            identity = get_or_allocate_compute_identity(user)
        except ValidationError:
            raise InvalidJob("This account cannot run compute jobs") from None
        busy = (
            ProjectService.objects.filter(
                project=hub_project, status__in=SERVICE_ACTIVE
            ).exists()
            or self._rows(caller, hub_project).filter(stopped_at__isnull=True).exists()
        )
        try:
            client.ensure_identity(identity.uid, user.username)
            client.ensure_project(
                project_id=hub_project.pk,
                gid=project_gid(hub_project),
                owner=hub_project.owner.username,
                slug=hub_project.slug,
                relabel=not busy,
            )
        except HelperError as exc:
            raise RunnerUnavailable(
                f"The project could not be prepared ({exc.code})"
            ) from None
        row = begin_workload(
            user_id=user.pk,
            tags=SlurmTags.for_project(hub_project.pk),
            workload=WorkloadSession.WORKLOAD_JOB,
            extra_tags={
                "scitex.token": caller.token_id or "",
                "scitex.project_access": project_access,
                "scitex.job_state": "queued",
            },
            cpus=cpus,
            memory_gb=memory_gb,
            max_seconds=time_limit_minutes * 60,
            label=LABEL,
        )
        try:
            out = client.submit_batch(
                service_id=str(row.session_id),
                project_id=hub_project.pk,
                uid=identity.uid,
                mode=project_access,
                cpus=cpus,
                mem_gb=memory_gb,
                time_min=time_limit_minutes,
                code=code,
            )
        except HelperError as exc:
            abandon_workload(row)
            if exc.code in _BUSY:
                raise QuotaExceeded(
                    "Too many compute jobs running; retry later"
                ) from None
            if exc.code in _INVALID:
                raise InvalidJob(f"The job was refused ({exc.code})") from None
            raise RunnerUnavailable(
                f"The job could not be started ({exc.code})"
            ) from None
        bind_job(row, out["job_id"])
        return self._shape(row, project)

    def get(self, *, caller, project, job_id):
        row = self._row(caller, project, job_id)
        if row is None:
            return None
        return self._shape(self._refresh(row), project)

    def list(self, *, caller, project, offset, limit):
        rows = list(
            self._rows(caller, self._hub_project(caller, project)).order_by(
                "-started_at"
            )[offset : offset + limit + 1]
        )
        items, refreshed = [], 0
        for row in rows[:limit]:
            if row.stopped_at is None and refreshed < MAX_REFRESH_PER_PAGE:
                refreshed += 1
                row = self._refresh(row)
            items.append(self._shape(row, project))
        return items, len(rows) > limit

    def cancel(self, *, caller, project, job_id):
        row = self._row(caller, project, job_id)
        if row is None:
            return None
        if row.stopped_at is None:
            try:
                self._plain_client().cancel(str(row.session_id))
            except HelperError as exc:
                if exc.code != "unknown_session":
                    raise RunnerUnavailable(
                        f"The job could not be cancelled ({exc.code})"
                    ) from None
            self._finish(row, "cancelled", {})
        return self._shape(row, project)

    def logs(self, *, caller, project, job_id, max_bytes):
        row = self._row(caller, project, job_id)
        if row is None:
            return None
        return read_log_tail(_sessions_root(), str(row.session_id), max_bytes)

    # -- state ----------------------------------------------------------------

    def _refresh(self, row):
        if row.stopped_at is not None:
            return row
        if not row.scheduler_job_id:
            return self._finish_if_overdue(row)
        try:
            status = self._plain_client().job_status(str(row.session_id))
        except HelperError as exc:
            if exc.code == "unknown_session":  # the helper has no record of it
                self._finish(row, "failed", {}, StopReason.LOST)
                return row
            return self._finish_if_overdue(row)  # else a later call refreshes it
        except RunnerUnavailable:
            return self._finish_if_overdue(row)
        state = status.get("state")
        exit_code = status.get("exit_code")
        if state == "completed":
            new = "succeeded" if exit_code == 0 else "failed"
        else:
            new = _STATES.get(state)
        if new is None:
            return self._finish_if_overdue(row)
        details = {
            "scitex.exit_code": exit_code,
            "scitex.cpu_s": status.get("cpu_s"),
            "scitex.elapsed_s": status.get("elapsed_s"),
        }
        if status.get("scheduler_state") in _OUR_FAULTS:
            self._finish(row, "failed", details, StopReason.LOST)
            return row
        if new in _ACTIVE_STATES:
            row.tags = {**row.tags, "scitex.job_state": new, **details}
            row.save(update_fields=["tags"])
            return self._finish_if_overdue(row)
        self._finish(row, new, details)
        return row

    @classmethod
    def _finish_if_overdue(cls, row):
        """A row still not terminal past its time limit + LOST_GRACE is lost."""
        limit = timedelta(seconds=row.max_seconds or 0)
        if timezone.now() > row.started_at + limit + LOST_GRACE:
            cls._finish(row, "failed", {}, StopReason.LOST)
        return row

    @staticmethod
    def _finish(row, state, details, reason=None):
        row.tags = {**row.tags, "scitex.job_state": state, **details}
        if reason == StopReason.LOST:  # the node, the record or the run is gone
            row.tags[WorkloadSession.FAULT_TAG] = "server"
        row.stopped_at = row.stopped_at or timezone.now()
        row.stop_reason = reason or _STOP_REASONS.get(state, StopReason.COMPLETED)
        row.save(update_fields=["tags", "stopped_at", "stop_reason"])
        meter_job(row)

    @staticmethod
    def _shape(row, project) -> dict:
        tags = row.tags or {}

        def iso(value):
            return value.isoformat() if value else None

        return {
            "id": str(row.session_id),
            "status": tags.get("scitex.job_state", "queued"),
            "project": project.id,
            "created_at": iso(row.started_at),
            "started_at": None,
            "finished_at": iso(row.stopped_at),
            "exit_code": tags.get("scitex.exit_code"),
            "cpus": row.cpus,
            "memory_gb": row.memory_gb,
            "time_limit_minutes": (row.max_seconds or 0) // 60,
            "project_access": tags.get("scitex.project_access", "ro"),
            "network": "none",
            "cpu_seconds": tags.get("scitex.cpu_s"),
            "wall_seconds": tags.get("scitex.elapsed_s"),
        }


_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def read_log_tail(root: Path, session_id: str, max_bytes: int) -> dict:
    """The last ``max_bytes`` of ``<root>/<session_id>/log``; links refused.

    The session dir and the log belong to the job's uid, so neither the
    directory nor the file may be followed through a link: each step is
    opened relative to its parent with ``O_NOFOLLOW`` and the log must be a
    regular file with exactly one link.
    """
    uuid.UUID(session_id)  # only ever a hub-issued id
    try:
        root_fd = os.open(root, _DIR_FLAGS)
    except OSError:
        raise RunnerUnavailable("Job logs are not available on this server") from None
    try:
        try:
            session_fd = os.open(session_id, _DIR_FLAGS, dir_fd=root_fd)
        except FileNotFoundError:
            return {"text": "", "truncated": False, "size": 0}
        except OSError:
            raise InvalidJob("The job's log is not readable") from None
        try:
            try:
                fd = os.open(
                    "log", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=session_fd
                )
            except FileNotFoundError:
                return {"text": "", "truncated": False, "size": 0}
            except OSError:
                raise InvalidJob("The job's log is not readable") from None
            try:
                info = os.fstat(fd)
                # A hard link (nlink > 1) could expose a file the job uid
                # linked in from elsewhere; the helper creates exactly one.
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise InvalidJob("The job's log is not readable")
                size = info.st_size
                start = max(0, size - max_bytes)
                os.lseek(fd, start, os.SEEK_SET)
                data = os.read(fd, max_bytes)
            finally:
                os.close(fd)
        finally:
            os.close(session_fd)
    finally:
        os.close(root_fd)
    return {
        "text": data.decode("utf-8", errors="replace"),
        "truncated": start > 0,
        "size": size,
    }


def outcome(job_id) -> dict:
    """What an answer about a finished job says besides the job itself.

    ``charged`` (with ``charged_usd``) from the ledger, and ``error`` when the
    time limit or our side ended it; ``{}`` while it runs.
    """
    from apps.infra.spend_app.credits import charged

    row = WorkloadSession.objects.filter(
        session_id=job_id, label=LABEL, stopped_at__isnull=False
    ).first()
    if row is None:
        return {}
    said = charged.told(charged.for_compute_job(job_id))
    if (row.tags or {}).get(WorkloadSession.FAULT_TAG):
        said["error"] = {
            "code": "compute.job_lost",
            "status": 500,
            "title": "Job lost",
            "detail": "the machine or the record of this job was lost",
            "retryable": True,
        }
    elif row.stop_reason == StopReason.EXPIRED:
        said["error"] = {
            "code": "compute.time_limit_reached",
            "status": 422,
            "title": "Time limit reached",
            "detail": f"the job reached its time limit of "
            f"{(row.max_seconds or 0) // 60} minutes (time_limit_minutes)",
            "retryable": False,
        }
    return said


def meter_job(row) -> None:
    """Debit the job's compute from the caller's credit, once per job.

    Allocation x wall time (cpus and memory as requested, SLURM's elapsed
    seconds, else the row's own start/stop span), at the catalog's
    CPU-Unit and memory rates, booked to the key that submitted it
    (operation ``compute.jobs.create``, ``job_id`` = the job). The idempotency
    key is per job, so a second refresh never books twice.

    A job that our side ended is booked at zero (the meter's rule for 5xx).
    """
    from apps.infra.spend_app.credits.meter import record_event

    tags = row.tags or {}
    elapsed = tags.get("scitex.elapsed_s")
    if not isinstance(elapsed, (int, float)) or elapsed <= 0:
        span = (row.stopped_at or timezone.now()) - row.started_at
        elapsed = max(span.total_seconds(), 0.0)
    if row.max_seconds:
        elapsed = min(elapsed, row.max_seconds)
    record_event(
        {
            "request_id": f"light-job-{row.session_id}",
            "job_id": str(row.session_id),
            "operation_id": "compute.jobs.create",
            "package": "compute",
            "status": 500 if tags.get(WorkloadSession.FAULT_TAG) else 200,
            "payer": "caller",
            "user_id": row.user_id,
            "token_id": tags.get("scitex.token") or "",
            "usage_kind": "light_job",
            "cpu_seconds": row.cpus * elapsed,
            "memory_gib_seconds": row.memory_gb * elapsed,
        }
    )
