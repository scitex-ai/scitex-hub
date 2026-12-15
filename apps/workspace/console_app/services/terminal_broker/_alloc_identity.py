"""Run an allocation as its hub user instead of root (see services/compute_user)."""

from __future__ import annotations

import logging

from ..compute_user import (
    broker_is_root,
    compute_home,
    foreign_user_data_binds,
    job_scratch_dir,
)

logger = logging.getLogger(__name__)


def adopt_compute_identity(alloc) -> None:
    """Give a root broker's allocation the user's uid/gid, home and scratch.

    The compute account is provisioned here on first use (and re-verified on
    every start): a uid the host gives to anyone else stops the start.
    A non-root broker cannot submit as another user, so it keeps the
    legacy paths it was handed.
    """
    if alloc.uid is None and not broker_is_root():
        return
    from ..compute_account import ensure_compute_account
    from ..compute_identity import compute_identity_for_username

    identity = compute_identity_for_username(alloc.username)
    if alloc.uid is not None and (alloc.uid, alloc.gid) != (identity.uid, identity.gid):
        raise RuntimeError(f"allocation uid {alloc.uid} is not {alloc.username}'s")
    ensure_compute_account(identity)
    alloc.uid, alloc.gid = identity.uid, identity.gid
    home = compute_home(alloc.uid)
    alloc.host_user_dir = home
    alloc.host_project_dir = home / "proj" / alloc.project_slug
    alloc.scratch_dir = job_scratch_dir(alloc.username, alloc.allocation_id)


def foreign_bind_error(alloc, script: str) -> str:
    if alloc.uid is None:
        return ""
    foreign = foreign_user_data_binds(script, alloc.uid)
    if not foreign:
        return ""
    return f"Refusing to start: binds outside {alloc.username}'s home: {foreign}"
