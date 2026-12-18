"""Read-only view of the compute host's accounts, for collision-proof compute uids.

The hub issues compute uids from its database, but the uid is used on a host
that has its own accounts: the host helper's ``scitex-u<uid>`` accounts, system
users, and accounts created by hand or by an earlier database. A uid the hub
hands out must therefore be free in ALL of these, not only in the hub table:

* the host ``passwd``/``group``/``subuid``/``subgid`` files (mounted read-only
  into the hub container, ``/host/etc`` by default) and this process's own
  name service (the container ``/etc``, which ``sbatch --uid`` resolves);
* the SLURM user list, whose compute users are named ``scitex-u<uid>``.

Nothing here writes. A source that is not there (no mount, no ``sacctmgr``)
contributes nothing; the host helper re-checks the host files as root before
it creates or uses an account.
"""

from __future__ import annotations

import grp
import os
import pwd
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

#: The host helper names compute accounts ``scitex-u<uid>`` and records the hub
#: user in the comment field; see deployment/host-setup/jupyter-helper.
ACCOUNT_PREFIX = "scitex-u"
_BINDING_RE = re.compile(r"\Ascitex-hub compute uid \(([^()]*)\)\Z")
_SLURM_USER_RE = re.compile(r"\Ascitex-u(\d+)\Z")
NOLOGIN = ("/usr/sbin/nologin", "/sbin/nologin")
SACCTMGR_TIMEOUT_SECONDS = 5


def account_name(uid: int) -> str:
    return f"{ACCOUNT_PREFIX}{uid}"


def binding_comment(hub_username: str) -> str:
    return f"scitex-hub compute uid ({hub_username})"


def etc_dirs() -> list[Path]:
    """The host's passwd/group files as mounted here (``SCITEX_HUB_HOST_ETC_DIRS``).

    This process's own accounts are read through the name service instead.
    """
    raw = os.environ.get("SCITEX_HUB_HOST_ETC_DIRS", "/host/etc")
    return [Path(p) for p in raw.split(":") if p.strip()]


@dataclass(frozen=True)
class Account:
    name: str
    uid: int
    gid: int
    comment: str
    home: str
    shell: str
    source: str

    @property
    def bound_to(self) -> str | None:
        """The hub user recorded by the helper, or None if not a helper account."""
        m = _BINDING_RE.match(self.comment)
        return m.group(1) if m else None


@dataclass(frozen=True)
class Group:
    name: str
    gid: int
    source: str


def _rows(path: Path) -> list[list[str]]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except (FileNotFoundError, NotADirectoryError, PermissionError):
        return []
    return [ln.split(":") for ln in text.splitlines() if ln and not ln.startswith("#")]


def accounts_with_uid(uid: int) -> list[Account]:
    """Every account holding ``uid``, in every passwd source and the name service."""
    found = []
    for d in etc_dirs():
        for f in _rows(d / "passwd"):
            if len(f) >= 7 and f[2].isdigit() and f[3].isdigit() and int(f[2]) == uid:
                found.append(Account(f[0], uid, int(f[3]), f[4], f[5], f[6], str(d)))
    try:
        e = pwd.getpwuid(uid)
        found.append(
            Account(e.pw_name, uid, e.pw_gid, e.pw_gecos, e.pw_dir, e.pw_shell, "nss")
        )
    except KeyError:
        pass
    return found


def groups_with_gid(gid: int) -> list[Group]:
    found = []
    for d in etc_dirs():
        for f in _rows(d / "group"):
            if len(f) >= 3 and f[2].isdigit() and int(f[2]) == gid:
                found.append(Group(f[0], gid, str(d)))
    try:
        found.append(Group(grp.getgrgid(gid).gr_name, gid, "nss"))
    except KeyError:
        pass
    return found


def in_subid_range(uid: int) -> bool:
    """True if a host account's subordinate id range covers ``uid``."""
    for d in etc_dirs():
        for name in ("subuid", "subgid"):
            for f in _rows(d / name):
                if len(f) == 3 and f[1].isdigit() and f[2].isdigit():
                    if int(f[1]) <= uid < int(f[1]) + int(f[2]):
                        return True
    return False


def slurm_compute_uids() -> set[int]:
    """uids of SLURM users named ``scitex-u<uid>``; empty if SLURM accounting is absent."""
    try:
        out = subprocess.run(
            ["sacctmgr", "-n", "-P", "show", "user", "format=user"],
            capture_output=True,
            text=True,
            timeout=SACCTMGR_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    if out.returncode != 0:
        return set()
    uids = set()
    for line in out.stdout.splitlines():
        m = _SLURM_USER_RE.match(line.strip())
        if m:
            uids.add(int(m.group(1)))
    return uids


def uid_taken(uid: int, slurm_uids: set[int] | None = None) -> str:
    """Why ``uid`` cannot be issued to a new hub user, or "" if it is free on the host."""
    accounts = accounts_with_uid(uid)
    if accounts:
        return f"account {accounts[0].name!r} ({accounts[0].source})"
    groups = groups_with_gid(uid)
    if groups:
        return f"group {groups[0].name!r} ({groups[0].source})"
    if in_subid_range(uid):
        return "inside a subordinate id range"
    if uid in (slurm_compute_uids() if slurm_uids is None else slurm_uids):
        return "SLURM user"
    return ""


def conflict(uid: int, gid: int, hub_username: str) -> str:
    """Why the host does NOT hold ``uid`` for ``hub_username``, or "" if it is safe.

    Safe means: no account holds the uid yet (it will be created), or every
    account holding it is the helper's ``scitex-u<uid>`` account recorded for
    this hub user, with gid == uid and no login shell. Anything else (another
    name, another hub user, a login shell, a foreign group on the gid) is a
    collision and must fail closed.
    """
    for acct in accounts_with_uid(uid):
        if acct.name != account_name(uid):
            return f"uid {uid} belongs to {acct.name!r} ({acct.source})"
        if acct.bound_to != hub_username:
            return f"{acct.name} is recorded for another hub user ({acct.source})"
        if acct.gid != gid or acct.shell not in NOLOGIN:
            return f"{acct.name} is not a locked-down compute account ({acct.source})"
    for group in groups_with_gid(gid):
        if group.name != account_name(uid):
            return f"gid {gid} belongs to group {group.name!r} ({group.source})"
    if in_subid_range(uid):
        return f"uid {uid} lies inside a subordinate id range"
    return ""
