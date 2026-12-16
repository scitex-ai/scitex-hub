"""Provision a hub user's compute account on first use, idempotently and fail closed.

Called before every job a root broker submits as the user (the workspace
allocation). Steps, each a no-op when already done:

1. the hub identity (uid == gid) exists and the host does not give the uid to
   anyone else (:func:`compute_identity.verify_compute_identity`);
2. the host account exists: the root host helper's ``ensure_identity`` creates
   ``scitex-u<uid>`` (no login shell, locked password, no supplementary group,
   the hub user recorded) plus the private compute home, or refuses if the uid
   or gid is held by someone else;
3. ``sbatch --uid`` in this container can resolve the uid: a root broker adds
   the same locked-down entry to the container's own ``/etc`` (a mirror of the
   host account; nothing on the host changes).

No SLURM association is created: the compute hosts do not enforce one.
"""

from __future__ import annotations

import logging
import os
import pwd
import subprocess

from . import host_accounts
from .compute_identity import ComputeIdentityError, verify_compute_identity
from .compute_user import broker_is_root

logger = logging.getLogger(__name__)

_CONTAINER_TOOL_TIMEOUT = 10


def _helper_socket() -> str:
    from .jupyter_lab._settings import _raw

    return _raw("HELPER_SOCKET")


def _host_account_exists(uid: int) -> bool:
    return any(a.source != "nss" for a in host_accounts.accounts_with_uid(uid))


def _ensure_on_host(identity) -> None:
    socket_path = _helper_socket()
    if not socket_path:
        if _host_account_exists(identity.uid):
            return  # created by the operator command; verified above
        raise ComputeIdentityError(
            f"no compute account for uid {identity.uid} and no host helper to create it "
            "(set SCITEX_HUB_JUPYTER_HELPER_SOCKET)"
        )
    from .jupyter_lab._helper_client import HelperClient, HelperError

    try:
        HelperClient(socket_path).ensure_identity(identity.uid, identity.username)
    except HelperError as exc:
        raise ComputeIdentityError(
            f"the host refused compute uid {identity.uid}: {exc.code}"
        ) from exc


def _run(argv: list[str]) -> None:
    result = subprocess.run(
        argv, capture_output=True, text=True, timeout=_CONTAINER_TOOL_TIMEOUT
    )
    if result.returncode != 0:
        raise ComputeIdentityError(
            f"{argv[0]} failed (rc={result.returncode}): {result.stderr.strip()}"
        )


def _mirror_in_container(identity) -> None:
    """Make this container's name service resolve the uid, as the host does."""
    try:
        pwd.getpwuid(identity.uid)
        return
    except KeyError:
        pass
    name = host_accounts.account_name(identity.uid)
    _run(["groupadd", "--system", "-f", "-g", str(identity.gid), name])
    _run(
        [
            "useradd", "--system", "-u", str(identity.uid), "-g", str(identity.gid),
            "-M", "-d", "/nonexistent", "-s", "/usr/sbin/nologin",
            "-c", host_accounts.binding_comment(identity.username), name,
        ]
    )  # fmt: skip
    _run(["passwd", "-l", name])


def ensure_compute_account(identity) -> None:
    """Make ``identity`` usable for a job, or raise :class:`ComputeIdentityError`."""
    verify_compute_identity(identity)
    _ensure_on_host(identity)
    verify_compute_identity(identity)  # what the helper made is what we expect
    if broker_is_root():
        _mirror_in_container(identity)
        verify_compute_identity(identity)
    logger.info(
        "compute account ready: uid %d for %s (pid %d)",
        identity.uid,
        identity.username,
        os.getpid(),
    )
