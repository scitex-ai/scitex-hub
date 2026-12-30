"""Many in-container Linux accounts in one write.

A new container knows none of the Hub's users, and the development start makes
their accounts before the web server answers. ``useradd`` rewrites and syncs four
files per person: 144 people took over four minutes on a busy disk (2026-12-25),
and some ran into the time limit. Here the same lines are added for everybody
missing, and each file is written once, under the lock ``useradd`` takes too.

Existing lines are never changed. Writing them takes root. The production start
makes no accounts: programs run there with the numeric UID alone.
"""

from __future__ import annotations

import ctypes
import os
import re
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

ETC = Path("/etc")
#: What Debian's ``useradd`` refuses, and what would break a line of the files.
_BAD_NAME = re.compile(r"^[-+~]|[:,/\s\x00-\x1f\x7f]|^$")


@dataclass(frozen=True)
class Account:
    name: str
    uid: int
    home: str


@dataclass
class Outcome:
    created: list[str] = field(default_factory=list)
    present: list[str] = field(default_factory=list)
    #: name -> why there is no account
    failed: dict[str, str] = field(default_factory=dict)


@contextmanager
def _password_files_locked(etc: Path):
    """The system's own lock on the files (``useradd`` waits for it as well)."""
    if etc != ETC:
        yield
        return
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.lckpwdf() != 0:  # waits up to 15 seconds
        raise OSError(ctypes.get_errno(), "the password files are locked or read-only")
    try:
        yield
    finally:
        libc.ulckpwdf()


def _append(path: Path, lines: list[str]) -> None:
    """Add *lines* to *path*: complete or not at all, with its owner and mode."""
    if not lines:
        return
    old = path.read_text(encoding="utf-8", errors="surrogateescape")
    if old and not old.endswith("\n"):
        old += "\n"
    about = path.stat()
    handle, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", errors="surrogateescape") as new:
            new.write(old + "".join(f"{line}\n" for line in lines))
            os.fchown(new.fileno(), about.st_uid, about.st_gid)
            os.fchmod(new.fileno(), about.st_mode & 0o7777)
            new.flush()
            os.fsync(new.fileno())
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _numbers(path: Path) -> dict[str, int]:
    """name -> uid (``passwd``) or gid (``group``)."""
    rows = (
        line.split(":")
        for line in path.read_text(
            encoding="utf-8", errors="surrogateescape"
        ).splitlines()
    )
    return {row[0]: int(row[2]) for row in rows if len(row) > 2 and row[2].isdigit()}


def _names(path: Path) -> set[str]:
    return {
        line.split(":", 1)[0]
        for line in path.read_text(
            encoding="utf-8", errors="surrogateescape"
        ).splitlines()
    }


def add_missing(accounts: list[Account], etc: Path = ETC) -> Outcome:
    """Make the accounts of *accounts* that do not exist yet; say what happened.

    The lines are those of ``groupadd --gid UID`` and ``useradd --uid UID --gid
    UID --no-create-home --shell /bin/bash``: a locked password, no home made.
    Raises ``OSError`` when the files cannot be written (no root, a full disk).
    """
    outcome = Outcome()
    with _password_files_locked(etc):
        users, groups = _numbers(etc / "passwd"), _numbers(etc / "group")
        shadowed, group_shadowed = _names(etc / "shadow"), _names(etc / "gshadow")
        uids, gids = set(users.values()), set(groups.values())
        lines: dict[str, list[str]] = {
            "gshadow": [],
            "shadow": [],
            "group": [],
            "passwd": [],
        }
        today = int(time.time() // 86400)
        for account in accounts:
            name, uid = account.name, account.uid
            if name in users:
                outcome.present.append(name)
                continue
            if _BAD_NAME.search(name):
                outcome.failed[name] = "not a possible account name"
                continue
            if ":" in account.home or "\n" in account.home:
                outcome.failed[name] = "not a possible home folder"
                continue
            if uid in uids:
                outcome.failed[name] = f"UID {uid} belongs to another account"
                continue
            if uid not in gids:
                if name in groups:
                    outcome.failed[name] = f"a group {name} exists with another GID"
                    continue
                lines["group"].append(f"{name}:x:{uid}:")
                if name not in group_shadowed:
                    lines["gshadow"].append(f"{name}:!::")
                groups[name] = uid
                gids.add(uid)
            if name not in shadowed:
                lines["shadow"].append(f"{name}:!:{today}:0:99999:7:::")
            lines["passwd"].append(f"{name}:x:{uid}:{uid}::{account.home}:/bin/bash")
            users[name] = uid
            uids.add(uid)
            outcome.created.append(name)
        # passwd last: an account that can be seen is complete.
        for file, new in lines.items():
            _append(etc / file, new)
    return outcome


# EOF
