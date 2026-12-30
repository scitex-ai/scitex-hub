"""Move the Hub's data folder and give each owner's folder to its compute uid.

The engine of ``manage.py migrate_user_data`` (operator ruling 2026-12-22,
uid 3522, 1a). A plan first (:func:`plan`), printed by the command; only
``--apply`` changes anything (:func:`apply`):

1. with a destination, every top-level entry of the data folder (the users
   and organizations roots, and the rest: ``ssh_keys``, ``.cache``, ...) is
   copied there. The source is never changed or removed: delete it once the
   Hub runs from the new place. An entry already at the destination is not
   copied again, so a re-run picks up where one stopped (a copy is made
   under ``.<name>.partial`` and renamed when complete);
2. the users and organizations roots become ``0711``;
3. each owner's folder with a compute identity is relabelled for it
   (``user_data_access.relabel``); one without is closed to others
   (``2770``) and gets its group on its first Workspace start.

The copy follows no symlink (it copies the link), crosses into no other
filesystem, and leaves devices, FIFOs and sockets out; each is reported.
What "Start over" took from projects (``users/.start-over``) is not copied: a
copy would lose whose files they are. The plan says how many sets stay behind.
"""

from __future__ import annotations

import dataclasses
import os
import shutil
import stat
from pathlib import Path
from typing import Optional

from .user_data_access import (
    Relabel,
    close_to_others,
    relabel,
    root_mode_change,
    secure_root,
    untraversable_ancestors,
)

USERS, ORGS = "users", "organizations"


@dataclasses.dataclass
class OwnerFolder:
    """One person's or organisation's folder and what happens to it."""

    kind: str  # "user" or "organization"
    name: str
    source: Path
    target: Path
    uid: Optional[int] = None
    gid: Optional[int] = None
    #: The relabel plan (on the source when it is still to be copied).
    relabel: Optional[Relabel] = None
    copy: bool = False
    error: str = ""


@dataclasses.dataclass
class Plan:
    source: Path
    target: Path
    owners: list
    #: Top-level entries copied as they are (``ssh_keys``, ``.cache``, ...).
    extras: list
    roots: list
    warnings: list


def compute_ids(kind: str, name: str) -> Optional[tuple[int, int]]:
    """``(uid, gid)`` of the compute identity of a person or an organisation."""
    from apps.workspace.console_app.models import ComputeIdentity

    if kind == "user":
        row = ComputeIdentity.objects.filter(user__username=name).first()
    else:
        from apps.infra.organizations_app.models import Organization

        org = Organization.objects.filter(slug=name).first()
        if org is None or org.service_account_id is None:
            return None
        row = ComputeIdentity.objects.filter(user_id=org.service_account_id).first()
    return (row.uid, row.gid) if row is not None else None


def _owner_dirs(root: Path) -> list[str]:
    if not root.is_dir():
        return []
    return sorted(
        entry.name
        for entry in os.scandir(root)
        if entry.is_dir(follow_symlinks=False) and not entry.name.startswith(".")
    )


def plan(users_root: Path, orgs_root: Path, to: Optional[Path]) -> Plan:
    """What :func:`apply` would do; changes nothing.

    *users_root* and *orgs_root* are this process's view
    (``config.data_roots``). With *to* they must share one parent, the data
    folder, which is copied to *to* entry by entry.
    """
    users_root, orgs_root = Path(users_root), Path(orgs_root)
    source = users_root.parent
    if to is not None and orgs_root.parent != source:
        raise ValueError(
            f"{users_root} and {orgs_root} are not in one data folder; "
            "move each with its own run (--users-root / --orgs-root)"
        )
    target = Path(to) if to is not None else source
    dst_users = target / users_root.name if to is not None else users_root
    dst_orgs = target / orgs_root.name if to is not None else orgs_root
    warnings = [
        f"{p} is not traversable by others (mode "
        f"{stat.S_IMODE(os.stat(p).st_mode):04o}): no compute uid gets in"
        for p in untraversable_ancestors(dst_users)
    ]
    from apps.infra.project_app.services import project_work
    from apps.infra.project_app.services.start_over import kept_in

    kept = kept_in(users_root) if to is not None else 0
    if kept:
        warnings.append(
            f"{kept} set(s) of files that \"Start over\" took from projects are NOT "
            f"copied: at {dst_users} nobody can bring them back. They stay in "
            f"{users_root / project_work.FOLDER}, where nothing deletes them after "
            "30 days any more; remove them with the old folder."
        )
    owners = []
    for kind, src_root, dst_root in (
        ("user", users_root, dst_users),
        ("organization", orgs_root, dst_orgs),
    ):
        for name in _owner_dirs(src_root):
            folder = OwnerFolder(kind, name, src_root / name, dst_root / name)
            folder.copy = to is not None and not folder.target.exists()
            ids = compute_ids(kind, name)
            if ids is not None:
                folder.uid, folder.gid = ids
                planned_on = folder.source if folder.copy else folder.target
                try:
                    folder.relabel = relabel(
                        planned_on, folder.uid, folder.gid, apply=False
                    )
                except PermissionError as exc:
                    if not folder.copy:
                        folder.error = str(exc)
                    # else: the copy is root's own and is relabelled after it
                except OSError as exc:
                    folder.error = str(exc)
            owners.append(folder)
    extras = []
    if to is not None and source.is_dir():
        skip = {users_root.name, orgs_root.name}
        extras = sorted(
            e.name
            for e in os.scandir(source)
            if e.name not in skip and not (target / e.name).exists()
        )
    roots = [
        root_mode_change(r) if r.exists() else f"{r}: create, mode 0711"
        for r in (dst_users, dst_orgs)
    ]
    return Plan(source, target, owners, extras, [r for r in roots if r], warnings)


def _copy_tree(src: Path, dst: Path) -> list[str]:
    """Copy *src* to *dst* (absent) through ``.<name>.partial``; what was left out."""
    left_out: list[str] = []
    top_dev = os.lstat(src).st_dev

    def ignore(dirpath, names):
        out = []
        for name in names:
            st = os.lstat(os.path.join(dirpath, name))
            if stat.S_ISLNK(st.st_mode) or stat.S_ISREG(st.st_mode):
                continue
            if stat.S_ISDIR(st.st_mode) and st.st_dev == top_dev:
                continue
            why = "another filesystem" if stat.S_ISDIR(st.st_mode) else "not a file"
            left_out.append(f"{os.path.join(dirpath, name)}: {why}")
            out.append(name)
        return out

    partial = dst.with_name(f".{dst.name}.partial")
    if partial.exists():
        shutil.rmtree(partial)
    os.mkdir(partial, 0o700)
    shutil.copytree(src, partial, symlinks=True, ignore=ignore, dirs_exist_ok=True)
    os.chmod(partial, 0o700)  # closed until relabelled
    os.rename(partial, dst)
    return left_out


def _copy_entry(src: Path, dst: Path) -> list[str]:
    if src.is_symlink():
        os.symlink(os.readlink(src), dst)
        return []
    if src.is_dir():
        return _copy_tree(src, dst)
    if src.is_file():
        shutil.copy2(src, dst)
        return []
    return [f"{src}: not a file"]


def _prepare_root(root: Path, log) -> None:
    root.mkdir(parents=True, exist_ok=True)
    changed = secure_root(root)
    if changed:
        log(changed)


def apply(p: Plan, users_root: Path, orgs_root: Path, log) -> int:
    """Carry out *p* (root only); *log* gets one line per step. Failures."""
    if os.geteuid() != 0:
        raise PermissionError("only root can give folders to compute uids")
    failures = 0
    moving = p.target != p.source
    if moving:
        # Also when it exists: a docker bind mount point is made 0755.
        p.target.mkdir(parents=True, exist_ok=True)
        log(secure_root(p.target) or f"{p.target}: 0711 (traversable, not listable)")
        for name in p.extras:
            for line in _copy_entry(p.source / name, p.target / name):
                log(f"left out {line}")
            log(f"copied {p.source / name} -> {p.target / name}")
    dst_users = p.target / Path(users_root).name if moving else Path(users_root)
    dst_orgs = p.target / Path(orgs_root).name if moving else Path(orgs_root)
    for root in (dst_users, dst_orgs):
        _prepare_root(root, log)
    for folder in p.owners:
        try:
            if folder.copy:
                for line in _copy_tree(folder.source, folder.target):
                    log(f"left out {line}")
                log(f"copied {folder.source} -> {folder.target}")
            if folder.uid is None:
                changed = close_to_others(folder.target)
                log(f"{folder.kind} {folder.name}: no compute identity; "
                    f"closed to others {changed or '(already)'}")  # fmt: skip
                continue
            report = relabel(folder.target, folder.uid, folder.gid, apply=True)
            log(f"{folder.kind} {folder.name}: {report.summary()}")
            for rel, why in report.skipped_examples:
                log(f"  left alone {rel}: {why}")
        except OSError as exc:
            failures += 1
            log(f"FAILED {folder.kind} {folder.name}: {exc}")
    return failures


# EOF
