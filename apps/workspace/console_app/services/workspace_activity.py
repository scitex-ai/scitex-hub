"""The Hub's own runs in a SciTeX Workspace, as activity its idle stop sees.

A Workspace (one SLURM allocation) is stopped after
``SPEND_CONTROLS["idle_stop_minutes"]`` without activity by the terminal
broker's ``IdleReaper``. The broker is its own process (``manage.py
run_terminal_broker``) and sees its terminals only; the pane's tools, the
catalogue listing, Writer's compile and a dev app's context builder run from
the web process (or any other caller, e.g. Celery). What all of them share is
the database, where the allocation already has its launch record: the record's
``tool_active_at`` says when such a run was last seen.

:func:`tool_run` stamps it when a run starts, every :func:`heartbeat_seconds`
while it goes on, and when it ends, so the idle clock restarts at the end.
There is no "busy" flag to clear: a caller that crashes stops stamping, and
the idle clock runs from its last stamp. A caller that hangs stops stamping at
the run's own timeout. Concurrent runs only move the stamp forward.

Spend-cap and restricted-account stops never read it.
"""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from typing import Iterator

from django.utils.translation import gettext as _

logger = logging.getLogger(__name__)

#: The longest time between two stamps of a run in progress.
HEARTBEAT_SECONDS = 20.0
#: How long past its timeout a run may still be ending (kill, last output).
GRACE_SECONDS = 60.0


def heartbeat_seconds() -> float:
    """Seconds between stamps: always well inside the idle limit."""
    from django.conf import settings

    limit = settings.SPEND_CONTROLS["idle_stop_minutes"] * 60
    return min(HEARTBEAT_SECONDS, limit / 3) if limit > 0 else HEARTBEAT_SECONDS


def _allocations(job_id):
    from apps.workspace.console_app.models import WorkloadSession

    return WorkloadSession.objects.filter(
        workload=WorkloadSession.WORKLOAD_TERMINAL,
        scheduler=WorkloadSession.SCHEDULER_SLURM,
        scheduler_job_id=str(job_id),
    )


def _stamp(job_id) -> None:
    """Record activity now. Never fails the run it is about."""
    from django.db import transaction
    from django.utils import timezone

    try:
        with transaction.atomic():
            stamped = _allocations(job_id).update(tool_active_at=timezone.now())
    except Exception:
        logger.exception("could not record a run in Workspace job %s", job_id)
        return
    if not stamped:
        logger.warning(
            "Workspace job %s has no launch record: its idle stop does not see "
            "the run in it",
            job_id,
        )


def _beat(job_id, ended: threading.Event, interval: float, until: float) -> None:
    from django.db import connection

    while not ended.wait(interval) and time.monotonic() < until:
        try:
            _stamp(job_id)
        finally:
            connection.close()  # this thread's own; a run may last long


@contextlib.contextmanager
def tool_run(job_id, *, timeout: float, grace: float = GRACE_SECONDS) -> Iterator[None]:
    """Keep Workspace job *job_id* active while the ``with`` block runs.

    *timeout* is the run's own; stamping stops *grace* seconds past it, so a
    caller that never comes back cannot keep the Workspace (it bills).
    """
    _stamp(job_id)
    ended = threading.Event()
    beat = threading.Thread(
        target=_beat,
        args=(job_id, ended, heartbeat_seconds(), time.monotonic() + timeout + grace),
        daemon=True,
        name="workspace-run-heartbeat",
    )
    beat.start()
    try:
        yield
    finally:
        ended.set()
        beat.join(timeout=5)
        _stamp(job_id)


def last_activity(username: str) -> float:
    """When a run was last seen in *username*'s Workspace (epoch; 0.0: never)."""
    from django.db.models import Max

    from apps.workspace.console_app.models import WorkloadSession

    last = WorkloadSession.objects.filter(
        user__username=username, workload=WorkloadSession.WORKLOAD_TERMINAL
    ).aggregate(last=Max("tool_active_at"))["last"]
    return last.timestamp() if last else 0.0


def stopped_since(job_id, since) -> str:
    """What to say of a run begun at *since* that failed because its Workspace
    was stopped under it, or "" (the Workspace was not stopped).

    Every stop closes the launch record before it cancels the job."""
    from apps.workspace.console_app.models import WorkloadSession

    row = _allocations(job_id).order_by("-started_at").first()
    if row is None or row.stopped_at is None or row.stopped_at < since:
        return ""
    reasons = WorkloadSession.StopReason
    why = {
        reasons.IDLE: _("it had been idle"),
        reasons.USER: _("it was stopped on the Workspace page"),
        reasons.SPEND_CAP: _("the computing time for this month was used up"),
        reasons.RESTRICTED: _("the account is restricted"),
        reasons.EXPIRED: _("its time limit was reached"),
    }.get(row.stop_reason, _("its job ended"))
    return _("The SciTeX Workspace was stopped while this ran: %(why)s.") % {"why": why}


__all__ = ["last_activity", "stopped_since", "tool_run"]

# EOF
