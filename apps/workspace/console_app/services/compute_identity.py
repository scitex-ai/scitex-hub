"""Allocate each hub user a stable POSIX uid/gid on first compute use.

Collision rules (a uid on the compute host is a security identity: whoever
holds it reads that uid's files):

* uids come from a dedicated range, ``[COMPUTE_UID_MIN, COMPUTE_UID_MAX]``;
* a uid is issued once: rows outlive their user (``SET_NULL``), the next uid is
  above every uid ever issued, and the database enforces uniqueness;
* allocation is serialised by a transaction-scoped advisory lock;
* a candidate is skipped if the HOST already knows it (an account, a group,
  a subordinate id range, a SLURM user), so a reset or restored database can
  never hand out a uid that already belongs to someone on the host;
* at use time :func:`verify_compute_identity` fails closed when the host
  account for the uid is not this user's.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.db.models import Max

from apps.workspace.console_app.models import ComputeIdentity

from . import host_accounts
from .compute_user import COMPUTE_UID_MAX, COMPUTE_UID_MIN, validate_posix_username

logger = logging.getLogger(__name__)

_ALLOCATE_ATTEMPTS = 5
#: pg_advisory_xact_lock key: "scitex-hub compute uid" (any constant unique to this use).
_ADVISORY_LOCK_KEY = 0x5C17E0_01D


class ComputeIdentityError(RuntimeError):
    """No safe compute identity can be issued or used (fail closed)."""


def _lock_allocation() -> None:
    if connection.vendor == "postgresql":
        with connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", [_ADVISORY_LOCK_KEY])


def _next_free_uid(start: int) -> int:
    slurm_uids = host_accounts.slurm_compute_uids()
    for uid in range(start, COMPUTE_UID_MAX + 1):
        why = host_accounts.uid_taken(uid, slurm_uids)
        if not why:
            return uid
        logger.warning("compute uid %d skipped: already on the host (%s)", uid, why)
    raise ComputeIdentityError(
        f"compute uid range {COMPUTE_UID_MIN}-{COMPUTE_UID_MAX} is exhausted"
    )


def get_or_allocate_compute_identity(user) -> ComputeIdentity:
    """Return the user's identity, allocating a fresh, host-free uid if they have none."""
    validate_posix_username(user.username)
    existing = ComputeIdentity.objects.filter(user=user).first()
    if existing:
        return existing
    for _ in range(_ALLOCATE_ATTEMPTS):
        try:
            with transaction.atomic():
                _lock_allocation()
                existing = ComputeIdentity.objects.filter(user=user).first()
                if existing:
                    return existing
                top = ComputeIdentity.objects.aggregate(top=Max("uid"))["top"]
                uid = _next_free_uid(max(COMPUTE_UID_MIN, (top or 0) + 1))
                return ComputeIdentity.objects.create(
                    user=user, username=user.username, uid=uid, gid=uid
                )
        except IntegrityError:
            # Without the lock (another database vendor) a concurrent
            # allocation can take this uid or this user's row: retry.
            existing = ComputeIdentity.objects.filter(user=user).first()
            if existing:
                return existing
    raise ComputeIdentityError(f"could not allocate a compute uid for {user.username}")


def compute_identity_for_username(username: str) -> ComputeIdentity:
    user = get_user_model().objects.get(username=username)
    return get_or_allocate_compute_identity(user)


def verify_compute_identity(identity: ComputeIdentity) -> ComputeIdentity:
    """Return ``identity``; raise :class:`ComputeIdentityError` unless the host
    holds (or can create) the uid for this user and no one else."""
    if not COMPUTE_UID_MIN <= identity.uid <= COMPUTE_UID_MAX:
        raise ComputeIdentityError(
            f"compute uid {identity.uid} is outside {COMPUTE_UID_MIN}-{COMPUTE_UID_MAX}"
        )
    why = host_accounts.conflict(identity.uid, identity.gid, identity.username)
    if why:
        raise ComputeIdentityError(why)
    return identity


@dataclass(frozen=True)
class Collision:
    uid: int
    username: str
    user_id: int | None
    reason: str

    @property
    def live(self) -> bool:
        """A signed-up user would run as this uid; a retired row is only a reservation."""
        return self.user_id is not None


def find_collisions() -> list[Collision]:
    """Every issued identity whose uid the host gives to someone else."""
    out = []
    for row in ComputeIdentity.objects.order_by("uid"):
        why = host_accounts.conflict(row.uid, row.gid, row.username)
        if not COMPUTE_UID_MIN <= row.uid <= COMPUTE_UID_MAX:
            why = why or f"outside {COMPUTE_UID_MIN}-{COMPUTE_UID_MAX}"
        if why:
            out.append(Collision(row.uid, row.username, row.user_id, why))
    return out


def retire_and_reissue(identity: ComputeIdentity) -> ComputeIdentity:
    """Detach a colliding identity (the uid stays reserved) and issue a fresh one."""
    user = identity.user
    if user is None:
        return identity
    with transaction.atomic():
        ComputeIdentity.objects.filter(pk=identity.pk).update(user=None)
    return get_or_allocate_compute_identity(user)
