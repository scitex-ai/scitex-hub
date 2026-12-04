"""Compute accounts ``scitex-u<uid>``: nologin, locked, in no group but their own.

A job's supplementary groups come from ``initgroups(account, gid)``. Because
the account is in no group, a job submitted with ``--gid=P`` holds exactly
``{P}``: one project, nothing else. So the helper refuses any existing
account that has gained a group, a shell or an unlocked password.
"""

from __future__ import annotations

from . import etc
from .config import Config
from .errors import HelperError
from .state import State
from .system import run, run_ok

NOLOGIN = ("/usr/sbin/nologin", "/sbin/nologin")


def account_name(uid: int) -> str:
    return f"scitex-u{uid}"


def _in_range(cfg: Config, uid: int) -> None:
    if not cfg.uid_min <= uid <= cfg.uid_max or uid in (0, cfg.hub_uid):
        raise HelperError("uid_out_of_range", str(uid))
    # A host account whose subuid range covers uid could become it in a
    # user namespace.
    for start, end in etc.subid_ranges(cfg.etc_dir):
        if start <= uid < end:
            raise HelperError("uid_in_subid_range", str(uid))


def _is_locked(cfg: Config, name: str) -> bool:
    # `passwd -S name` -> "name L 2026-12-03 ..." (L or LK = locked)
    result = run(cfg, "passwd", ["-S", name])
    fields = result.stdout.split()
    return result.returncode == 0 and len(fields) >= 2 and fields[1] in ("L", "LK")


def check_account(cfg: Config, uid: int) -> str:
    """Return the account name if ``uid`` is a compliant compute account, else raise."""
    _in_range(cfg, uid)
    name = account_name(uid)
    entry = etc.user_by_uid(cfg.etc_dir, uid)
    if entry is None:
        raise HelperError("no_account", name)
    if entry.name != name:
        raise HelperError("uid_taken", f"uid {uid} belongs to {entry.name!r}")
    if entry.gid != uid:
        raise HelperError("bad_primary_group", name)
    if entry.shell not in NOLOGIN:
        raise HelperError("has_shell", name)
    if etc.supplementary_gids(cfg.etc_dir, name):
        raise HelperError("has_groups", name)
    if not _is_locked(cfg, name):
        raise HelperError("not_locked", name)
    return name


def _create(cfg: Config, uid: int, name: str, hub_username: str) -> None:
    if etc.user_by_name(cfg.etc_dir, name) is not None:
        raise HelperError("name_taken", name)
    group = etc.group_by_gid(cfg.etc_dir, uid)
    if group is not None and group.name != name:
        raise HelperError("gid_taken", f"gid {uid} is {group.name!r}")
    if group is None:
        if etc.group_by_name(cfg.etc_dir, name) is not None:
            raise HelperError("name_taken", f"group {name}")
        run_ok(cfg, "groupadd", ["--system", "-g", str(uid), name])
    run_ok(
        cfg,
        "useradd",
        [
            "--system", "-u", str(uid), "-g", str(uid), "-M",
            "-d", "/nonexistent", "-s", NOLOGIN[0],
            "-c", f"scitex-hub compute uid ({hub_username})", name,
        ],
    )  # fmt: skip
    run_ok(cfg, "passwd", ["-l", name])


def ensure_identity(cfg: Config, state: State, uid: int, hub_username: str) -> str:
    """Create or verify ``scitex-u<uid>`` and bind it to ``hub_username`` once."""
    _in_range(cfg, uid)
    name = account_name(uid)
    with state.locked() as data:
        bound = data["identities"].get(str(uid))
        if bound is not None and bound != hub_username:
            raise HelperError("uid_bound_to_other_user", str(uid))
        if etc.user_by_uid(cfg.etc_dir, uid) is None:
            _create(cfg, uid, name, hub_username)
        check_account(cfg, uid)
        data["identities"][str(uid)] = hub_username
    return name
