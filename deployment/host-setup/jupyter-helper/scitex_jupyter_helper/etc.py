"""Read ``passwd``/``group``/``subuid``/``subgid`` from the configured etc dir.

The helper hosts resolve accounts from files only (no LDAP/SSSD), and so does
slurmd. Reading the files directly keeps the helper's view identical to what
``useradd`` wrote, and lets tests point it at a scratch etc dir.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PasswdEntry:
    name: str
    uid: int
    gid: int
    home: str
    shell: str
    comment: str = ""


@dataclass(frozen=True)
class GroupEntry:
    name: str
    gid: int
    members: tuple[str, ...]


def _lines(path: Path) -> list[list[str]]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    return [ln.split(":") for ln in text.splitlines() if ln and not ln.startswith("#")]


def passwd(etc: Path) -> list[PasswdEntry]:
    out = []
    for f in _lines(etc / "passwd"):
        if len(f) >= 7 and f[2].isdigit() and f[3].isdigit():
            out.append(PasswdEntry(f[0], int(f[2]), int(f[3]), f[5], f[6], f[4]))
    return out


def group(etc: Path) -> list[GroupEntry]:
    out = []
    for f in _lines(etc / "group"):
        if len(f) >= 4 and f[2].isdigit():
            members = tuple(m for m in f[3].split(",") if m)
            out.append(GroupEntry(f[0], int(f[2]), members))
    return out


def user_by_uid(etc: Path, uid: int) -> PasswdEntry | None:
    return next((e for e in passwd(etc) if e.uid == uid), None)


def user_by_name(etc: Path, name: str) -> PasswdEntry | None:
    return next((e for e in passwd(etc) if e.name == name), None)


def group_by_gid(etc: Path, gid: int) -> GroupEntry | None:
    return next((g for g in group(etc) if g.gid == gid), None)


def group_by_name(etc: Path, name: str) -> GroupEntry | None:
    return next((g for g in group(etc) if g.name == name), None)


def supplementary_gids(etc: Path, name: str) -> list[int]:
    """gids of every group that lists ``name`` as a member (as initgroups adds)."""
    return sorted(g.gid for g in group(etc) if name in g.members)


def subid_ranges(etc: Path) -> list[tuple[int, int]]:
    """``(start, end_exclusive)`` of every subuid/subgid entry."""
    ranges = []
    for name in ("subuid", "subgid"):
        for f in _lines(etc / name):
            if len(f) == 3 and f[1].isdigit() and f[2].isdigit():
                ranges.append((int(f[1]), int(f[1]) + int(f[2])))
    return ranges
