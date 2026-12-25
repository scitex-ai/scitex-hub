"""Fail-closed guard: a JupyterLab may run only as an isolated per-user job.

A JupyterLab is arbitrary code execution. The removed launcher submitted
``sbatch`` from the hub itself. A non-root hub (prod: uid 1000, which owns
every tenant's data) cannot pass ``--uid``, so every job ran as the hub's own
uid, without a sandbox.

The only launch this module accepts is one that runs:

* as the user's allocated compute uid (``>= COMPUTE_UID_BASE``), never as
  the hub's uid and never as root;
* inside host Apptainer (``--containall --no-home --cleanenv``), submitted
  by the privileged host helper that renders a fixed job script.

:func:`require_isolated_launcher` returns that launcher only when the host
helper socket and the separate notebook domain are configured and the helper
answers ``health`` with a verified image; otherwise it refuses. The proxy also
refuses any row that was not written by the isolated launcher
(:data:`ISOLATION_MARKER`), so a row left over from the removed launcher can
never be reached again.
"""

from __future__ import annotations

import os

from django.core.exceptions import ValidationError

from ..compute_user import COMPUTE_UID_BASE

#: Written into ``ProjectService.config["isolation"]`` by the isolated
#: launcher. The proxy connects only to rows that carry exactly this value.
ISOLATION_MARKER = "apptainer-helper-v1"


class JupyterNotIsolated(ValidationError):
    """The job would not run as an isolated per-user uid; nothing is submitted."""


def require_isolated_identity(uid, *, hub_uid: int | None = None) -> int:
    """Return ``uid`` if a job may run as it, else raise :class:`JupyterNotIsolated`.

    ``uid`` must be a hub-issued compute uid (``>= COMPUTE_UID_BASE``). It
    must also differ from the uid the hub runs as: if the hub's own uid were
    ever in that range, a job as it would still act as the hub.
    """
    hub_uid = os.geteuid() if hub_uid is None else hub_uid
    if not isinstance(uid, int) or isinstance(uid, bool):
        raise JupyterNotIsolated("JupyterLab refused: no compute uid for this user")
    if uid < COMPUTE_UID_BASE:
        raise JupyterNotIsolated(
            f"JupyterLab refused: uid {uid} is not a per-user compute uid "
            f"(>= {COMPUTE_UID_BASE})"
        )
    if uid == hub_uid:
        raise JupyterNotIsolated(
            "JupyterLab refused: the job would run as the hub's own uid"
        )
    return uid


def require_isolated_launcher():
    """Return the isolated launcher, or raise :class:`JupyterNotIsolated`.

    Refuses unless the notebook domain is set (and is not a hub host), the
    helper socket is set, and the helper answers ``health`` with a verified
    image. There is deliberately no setting that bypasses it.
    """
    from ._isolated import IsolatedLauncher

    return IsolatedLauncher.from_settings()


def is_isolated_row(service) -> bool:
    """True only for a row written by the isolated launcher."""
    return (service.config or {}).get("isolation") == ISOLATION_MARKER
