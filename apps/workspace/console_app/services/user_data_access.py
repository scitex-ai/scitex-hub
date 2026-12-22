"""Who may read and write a person's or an organisation's data folder.

Operator ruling 2026-12-22 (uid 3522, option 1a): user data lives in a
dedicated place (``config.data_roots``), and each owner's folder is reachable,
read-write, by that owner's compute account only, while the Hub (root) keeps
full access. ``setfacl`` is not assumed (the dev host has none), so this is
plain POSIX ownership and modes:

========================  =====================  ==========================
what                      owner : group          mode
========================  =====================  ==========================
users / organizations     unchanged (root)       ``0711``: traverse, no list
root (:data:`ROOT_MODE`)
an owner's folder and     unchanged : compute    ``2770``: setgid, owner and
every folder in it        group (``scitex-u<uid>``)  group rwx, others nothing
a file the compute uid    unchanged : compute    unchanged (its own choice:
owns                      group                  an ssh key stays ``0600``)
any other file (the       unchanged : compute    group = owner's bits,
Hub's, root-owned)        group                  others nothing
========================  =====================  ==========================

Why: the compute uid's only group is its own (gid == uid, no supplementary
group), so the group grants it, and only it, the Hub's files. setgid makes
every folder and file created later inherit that group; the Hub process
runs with umask :data:`HUB_UMASK` (``002``, ``apps.ConsoleAppConfig.ready``)
so what it writes there is group-writable at once. Ownership is never
changed: the Hub keeps owning what it wrote and the compute uid what it
wrote, so no file changes hands. The roots are ``0711`` so another compute
uid can traverse to its own folder but cannot list who else has one, and
``2770`` on the folder itself shuts it out. A non-root Hub (prod, uid 1000)
cannot change a group it is not in and keeps its own model
(``accounts_app.services.unix_user.ensure_user_data_dir``, the host helper).

Migrated in bulk, once, by ``manage.py migrate_user_data`` (the full walk,
:func:`relabel`). A root broker, when it adopts the compute identity
(``terminal_broker._alloc_identity``), only checks and repairs the top of the
owner's folder on every Workspace start and attach (:func:`check_owner_home`,
O(1)); setgid and the Hub's umask keep everything below it right.

Every step works on fds opened with ``O_NOFOLLOW`` and re-checked against
the ``lstat`` it was planned from, as the host helper does
(``deployment/host-setup/jupyter-helper/scitex_jupyter_helper/projects.py``):
the compute uid can write here and so can plant a symlink, and root must
never chmod or chown through one. Symlinks, devices, FIFOs and sockets are
left alone, and so are a file with more than one hard link (it could be an
outside file linked in), anything owned by a uid that is neither the Hub nor
this compute uid, and other filesystems mounted inside (an SSHFS project).
"""

from __future__ import annotations

import dataclasses
import os
import stat
from pathlib import Path

#: The users and organizations roots: everyone may traverse, nobody list.
ROOT_MODE = 0o711
#: An owner's folder and every folder in it.
DIR_MODE = 0o2770
#: The umask of a root Hub process: what it writes is group-writable.
HUB_UMASK = 0o002
#: How many example changes a plan keeps (the counts are always complete).
SAMPLE = 20
#: A Workspace start relabels a folder that does not have the compute group
#: yet only when it holds at most this many entries (a new owner's skeleton).
START_WALK_LIMIT = 1000


class TooLarge(RuntimeError):
    """:func:`relabel` saw more entries than its *limit*."""


class NotMigrated(RuntimeError):
    """An owner's folder that ``manage.py migrate_user_data`` has not relabelled."""


_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


@dataclasses.dataclass(frozen=True)
class OwnerHomes:
    """An owner's data folder: ``hub`` as this process sees it, ``compute`` as
    the compute nodes do (``config.data_roots``; ``SLURM_*_DATA_ROOT``)."""

    username: str
    hub: Path
    compute: Path
    organization: bool = False

    @classmethod
    def person(cls, username: str) -> "OwnerHomes":
        from apps.workspace.console_app.views.terminal.config import (
            SLURM_USER_DATA_ROOT,
        )
        from config.data_roots import user_data_dir

        from .compute_user import validate_posix_username

        name = validate_posix_username(username)
        return cls(name, user_data_dir(name), Path(SLURM_USER_DATA_ROOT) / name)

    @classmethod
    def organisation(cls, slug: str) -> "OwnerHomes":
        from apps.workspace.console_app.views.terminal.config import (
            SLURM_ORG_DATA_ROOT,
        )
        from config.data_roots import org_data_dir

        from .compute_user import validate_posix_username

        name = validate_posix_username(slug)
        return cls(name, org_data_dir(name), Path(SLURM_ORG_DATA_ROOT) / name, True)


def apply_hub_umask(euid: int | None = None) -> int | None:
    """Set :data:`HUB_UMASK` in a root Hub process; the previous umask, or
    ``None`` when not root (a non-root Hub keeps the umask it was given).

    Process-wide on purpose: every writer (uploads, ``hub_files_create``, app
    operations, git, Writer) inherits it, and none can forget it. Files that
    must stay private set their mode themselves (``ssh_service`` chmods its
    keys 0600), as they already must under any umask.
    """
    if (os.geteuid() if euid is None else euid) != 0:
        return None
    return os.umask(HUB_UMASK)


def owner_homes(username: str) -> OwnerHomes:
    """The folder of the Workspace account *username*: an organisation's
    service account has its organisation's, anyone else their own."""
    from django.contrib.auth import get_user_model

    from apps.infra.organizations_app.service_account import organization_of

    user = get_user_model().objects.get(username=username)
    org = organization_of(user)
    if org is not None:
        return OwnerHomes.organisation(org.slug)
    return OwnerHomes.person(username)


def compute_data_roots() -> list[Path]:
    """The roots a job may reach its OWN folder in, and nobody else's."""
    from apps.workspace.console_app.views.terminal.config import (
        SLURM_ORG_DATA_ROOT,
        SLURM_USER_DATA_ROOT,
    )

    return [Path(SLURM_USER_DATA_ROOT), Path(SLURM_ORG_DATA_ROOT)]


def file_mode(mode: int, owner_uid: int, uid: int) -> int:
    """The mode a file gets: the compute uid's own as it set it, any other with
    group = owner's bits and nothing for others. setuid/setgid never survive
    (the kernel drops them on a change of group anyway)."""
    if owner_uid == uid:
        return stat.S_IMODE(mode) & ~(stat.S_ISUID | stat.S_ISGID)
    owner = (mode >> 6) & 7
    return (owner << 6) | (owner << 3)


@dataclasses.dataclass
class Relabel:
    """What :func:`relabel` changed (or, as a plan, would change)."""

    home: Path
    gid: int
    applied: bool
    changed: int = 0
    unchanged: int = 0
    skipped: int = 0
    #: ``(relative path, "gid 0 -> 20001, mode 0644 -> 0660")`` examples.
    examples: list = dataclasses.field(default_factory=list)
    #: ``(relative path, why)`` examples of what was left alone.
    skipped_examples: list = dataclasses.field(default_factory=list)

    def _change(self, rel: str, lst: os.stat_result, mode: int) -> None:
        self.changed += 1
        if len(self.examples) < SAMPLE:
            self.examples.append(
                (
                    rel,
                    f"gid {lst.st_gid} -> {self.gid}, "
                    f"mode {stat.S_IMODE(lst.st_mode):04o} -> {mode:04o}",
                )
            )

    def _skip(self, rel: str, why: str) -> None:
        self.skipped += 1
        if len(self.skipped_examples) < SAMPLE:
            self.skipped_examples.append((rel, why))

    def summary(self) -> str:
        verb = "changed" if self.applied else "to change"
        return (
            f"{self.home}: {self.changed} {verb}, {self.unchanged} already right, "
            f"{self.skipped} left alone (gid {self.gid})"
        )


def _label_fd(fd: int, lst: os.stat_result, gid: int, mode: int) -> bool:
    """chgrp + chmod the entry open as *fd*, if it is still the one planned."""
    st = os.fstat(fd)
    if (st.st_dev, st.st_ino) != (lst.st_dev, lst.st_ino):
        return False
    if st.st_gid != gid:
        os.fchown(fd, -1, gid)
    if stat.S_IMODE(os.fstat(fd).st_mode) != mode:
        os.fchmod(fd, mode)  # after the chown, which may clear setgid
    return True


def _visit(report, dirfd, name, rel, lst, top_dev, uid, allowed, apply) -> str:
    """Label one entry; ``"prune"`` when it is a folder not to descend into."""
    is_dir = stat.S_ISDIR(lst.st_mode)
    if stat.S_ISLNK(lst.st_mode):
        return ""  # a link has no mode of its own; never followed
    if is_dir and lst.st_dev != top_dev:
        report._skip(rel, "another filesystem is mounted here")
        return "prune"
    if not (is_dir or stat.S_ISREG(lst.st_mode)):
        report._skip(rel, "not a file or folder")
        return ""
    if lst.st_uid not in allowed:
        report._skip(rel, f"owned by uid {lst.st_uid}")
        return "prune" if is_dir else ""
    if not is_dir and lst.st_nlink > 1:
        report._skip(rel, f"{lst.st_nlink} hard links")
        return ""
    mode = DIR_MODE if is_dir else file_mode(lst.st_mode, lst.st_uid, uid)
    if lst.st_gid == report.gid and stat.S_IMODE(lst.st_mode) == mode:
        report.unchanged += 1
        return ""
    if not apply:
        report._change(rel, lst, mode)
        return ""
    try:
        fd = os.open(name, _DIR_FLAGS if is_dir else _FILE_FLAGS, dir_fd=dirfd)
    except OSError as exc:
        report._skip(rel, f"could not open: {exc.strerror}")
        return "prune" if is_dir else ""
    try:
        if _label_fd(fd, lst, report.gid, mode):
            report._change(rel, lst, mode)
            return ""
        report._skip(rel, "replaced while being changed")
        return "prune" if is_dir else ""
    finally:
        os.close(fd)


def relabel(
    home: Path, uid: int, gid: int, *, apply: bool, limit: int | None = None
) -> Relabel:
    """Give *home* and everything in it the compute group (see the module doc).

    The full walk: ``manage.py migrate_user_data`` runs it once per owner;
    a Workspace start never does on a migrated folder (:func:`check_owner_home`).
    With ``apply=False`` nothing changes: the result is the plan. With
    *limit*, :class:`TooLarge` is raised as soon as more entries than that
    are seen (use it with ``apply=False``, so nothing has changed yet).
    Raises ``OSError`` when *home* itself cannot be opened (missing, or a
    symlink).
    """
    report = Relabel(home=Path(home), gid=gid, applied=apply)
    allowed = {0, os.geteuid(), uid}
    top_fd = os.open(home, _DIR_FLAGS)
    try:
        top = os.fstat(top_fd)
        if top.st_uid not in allowed:
            raise PermissionError(f"{home} is owned by uid {top.st_uid}")
        if top.st_gid == gid and stat.S_IMODE(top.st_mode) == DIR_MODE:
            report.unchanged += 1
        else:
            report._change(".", top, DIR_MODE)
            if apply:
                _label_fd(top_fd, top, gid, DIR_MODE)
        walk = os.fwalk(".", dir_fd=top_fd, follow_symlinks=False)
        for root, dirnames, filenames, dirfd in walk:
            for name in list(dirnames) + filenames:
                rel = os.path.normpath(os.path.join(root, name))
                try:
                    lst = os.stat(name, dir_fd=dirfd, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                verdict = _visit(
                    report, dirfd, name, rel, lst, top.st_dev, uid, allowed, apply
                )
                seen = report.changed + report.unchanged + report.skipped
                if limit is not None and seen > limit:
                    raise TooLarge(f"{home} holds more than {limit} entries")
                if verdict == "prune" and name in dirnames:
                    dirnames.remove(name)
    finally:
        os.close(top_fd)
    return report


def root_mode_change(root: Path) -> str:
    """What :func:`secure_root` would change on *root* (``""``: nothing)."""
    mode = stat.S_IMODE(os.stat(root, follow_symlinks=False).st_mode)
    if mode == ROOT_MODE:
        return ""
    return f"{root}: mode {mode:04o} -> {ROOT_MODE:04o}"


def secure_root(root: Path) -> str:
    """Make *root* traversable but not listable (``0711``); what changed."""
    fd = os.open(root, _DIR_FLAGS)
    try:
        mode = stat.S_IMODE(os.fstat(fd).st_mode)
        if mode == ROOT_MODE:
            return ""
        os.fchmod(fd, ROOT_MODE)
        return f"{root}: mode {mode:04o} -> {ROOT_MODE:04o}"
    finally:
        os.close(fd)


def close_to_others(home: Path) -> str:
    """An owner without a compute uid yet: :data:`DIR_MODE` on the folder
    itself (its group stays until the first Workspace start); what changed."""
    fd = os.open(home, _DIR_FLAGS)
    try:
        mode = stat.S_IMODE(os.fstat(fd).st_mode)
        if mode == DIR_MODE:
            return ""
        os.fchmod(fd, DIR_MODE)
        return f"{home}: mode {mode:04o} -> {DIR_MODE:04o}"
    finally:
        os.close(fd)


def check_owner_home(home: Path, uid: int, gid: int) -> list[str]:
    """The Workspace start/attach repair; what changed.

    O(1) on a migrated folder: the root above *home* to ``0711``, and *home*
    and its ``proj/`` to :data:`DIR_MODE`, nothing below them. Once the
    folder has the compute group, setgid and the Hub's umask keep what is
    added below it right, so a walk on every start would only put unbounded
    work in the path the user waits on.

    A folder without the compute group yet was never migrated. A new
    owner's (the Hub's skeleton, up to :data:`START_WALK_LIMIT` entries) is
    relabelled whole here; anything bigger raises :class:`NotMigrated` and
    is left to ``manage.py migrate_user_data``.
    """
    home = Path(home)
    changes = [secure_root(home.parent)]
    tops = [home] + ([home / "proj"] if os.path.lexists(home / "proj") else [])
    stats = [os.lstat(p) for p in tops]
    for path, lst in zip(tops, stats, strict=True):
        if not stat.S_ISDIR(lst.st_mode):
            raise PermissionError(f"{path} is not a folder")
        if lst.st_uid not in {0, os.geteuid(), uid}:
            raise PermissionError(f"{path} is owned by uid {lst.st_uid}")
    if all(lst.st_gid == gid for lst in stats):
        for path, lst in zip(tops, stats, strict=True):
            if stat.S_IMODE(lst.st_mode) == DIR_MODE:
                continue
            fd = os.open(path, _DIR_FLAGS)
            try:
                if _label_fd(fd, lst, gid, DIR_MODE):
                    changes.append(
                        f"{path}: mode {stat.S_IMODE(lst.st_mode):04o} -> "
                        f"{DIR_MODE:04o}"
                    )
            finally:
                os.close(fd)
        return [c for c in changes if c]
    try:
        relabel(home, uid, gid, apply=False, limit=START_WALK_LIMIT)
    except TooLarge:
        raise NotMigrated(
            f"{home} was never given to compute uid {uid} and holds more than "
            f"{START_WALK_LIMIT} entries: run `manage.py migrate_user_data` "
            "(dry run), then `manage.py migrate_user_data --apply`"
        ) from None
    changes.append(relabel(home, uid, gid, apply=True).summary())
    return [c for c in changes if c]


def untraversable_ancestors(path: Path) -> list[Path]:
    """Ancestors of *path* (as this process sees it) that others cannot traverse.

    A compute uid needs ``o+x`` on every folder above the data roots (the
    dev host's ``/home/<operator>`` was ``0750``: no compute uid got in).
    """
    out = []
    for parent in Path(path).resolve().parents:
        try:
            mode = os.stat(parent).st_mode
        except OSError:
            continue
        if not mode & stat.S_IXOTH:
            out.append(parent)
    return out


# EOF
