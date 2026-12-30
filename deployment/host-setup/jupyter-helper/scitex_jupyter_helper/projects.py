"""Project directories: resolve without following symlinks, give them a project group.

Layout set here (design 7.1):
``<data_root>/<owner>/proj/<slug>`` owned by ``hub_uid:sxp-<id>``, mode
2770, ACL ``u:<hub>:rwx``, plus the same default ACL. A job holding only gid
P can then use this project and no other, and the hub keeps access to files
that job uids create.

Every filesystem step works on fds opened with ``O_NOFOLLOW``. A member who
can write in the project can plant symlinks; the helper runs as root and
must never chown or chmod through one.
"""

from __future__ import annotations

import os
import stat

from . import acl, etc
from .bound_folder import identity, open_below
from .config import Config
from .errors import HelperError
from .state import State
from .system import run_ok

DIR_MODE = 0o2770
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def group_name(project_id: int) -> str:
    return f"sxp-{project_id}"


def open_project_dir(cfg: Config, owner: str, slug: str) -> tuple[int, str]:
    """``(fd, path)`` of the project dir, opened component by component, no symlinks."""
    fd = os.open(cfg.data_root, _DIR_FLAGS)
    try:
        for part in (owner, "proj", slug):
            try:
                nxt = os.open(part, _DIR_FLAGS, dir_fd=fd)
            except OSError as exc:
                raise HelperError(
                    "bad_project_path", f"{part}: {exc.strerror}"
                ) from None
            os.close(fd)
            fd = nxt
        st = os.fstat(fd)
        if st.st_uid != cfg.hub_uid:
            raise HelperError("project_not_hub_owned", f"uid {st.st_uid}")
    except BaseException:
        os.close(fd)
        raise
    return fd, str(cfg.data_root / owner / "proj" / slug)


def checked_identity(cfg: Config, project: dict) -> str:
    """The identity of a recorded project's folder, opened now without following
    a link. It must still be the very folder :func:`ensure_project` checked."""
    known = project.get("folder")
    if not known:  # recorded by an older helper; the next ensure_project adds it
        raise HelperError("project_not_checked")
    root = str(cfg.data_root).rstrip("/") + "/"
    parts = project["path"].removeprefix(root).split("/")
    fd = open_below(cfg.data_root, parts, "project_folder_changed")
    try:
        if identity(fd) != known:
            raise HelperError("project_folder_changed", "another folder")
    finally:
        os.close(fd)
    return known


def _check_gid(cfg: Config, gid: int) -> None:
    if not cfg.gid_min <= gid <= cfg.gid_max:
        raise HelperError("gid_out_of_range", str(gid))
    for start, end in etc.subid_ranges(cfg.etc_dir):
        if start <= gid < end:
            raise HelperError("gid_in_subid_range", str(gid))


def _ensure_group(cfg: Config, project_id: int, gid: int) -> None:
    name = group_name(project_id)
    by_gid = etc.group_by_gid(cfg.etc_dir, gid)
    by_name = etc.group_by_name(cfg.etc_dir, name)
    if by_gid is None and by_name is None:
        run_ok(cfg, "groupadd", ["-g", str(gid), name])
        return
    if by_gid is None or by_name is None or by_gid.name != name:
        raise HelperError("group_conflict", f"{name} / gid {gid}")
    if by_gid.members:
        raise HelperError("group_has_members", name)


def _label_dir(cfg: Config, fd: int, gid: int) -> None:
    os.fchown(fd, cfg.hub_uid, gid)
    os.fchmod(fd, DIR_MODE)
    blob = acl.encode(owner=7, named_user=(cfg.hub_uid, 7), group=7, other=0)
    acl.set_on_fd(fd, acl.ACCESS, blob)
    acl.set_on_fd(fd, acl.DEFAULT, blob)


def _label_file(cfg: Config, fd: int, gid: int, mode: int) -> None:
    owner = (mode >> 6) & 7
    os.fchown(fd, -1, gid)
    os.fchmod(fd, (mode & 0o700) | (owner << 3))
    blob = acl.encode(
        owner=owner, named_user=(cfg.hub_uid, owner), group=owner, other=0
    )
    acl.set_on_fd(fd, acl.ACCESS, blob)


def _owner_allowed(cfg: Config, uid: int) -> bool:
    return uid == cfg.hub_uid or cfg.uid_min <= uid <= cfg.uid_max


def relabel(cfg: Config, top_fd: int, gid: int, max_entries: int | None = None) -> dict:
    """Give every dir and regular file under ``top_fd`` the project group.

    Symlinks, devices, FIFOs and sockets are skipped. So are files owned by
    anyone but the hub or a compute uid, and files with more than one hard
    link, which could be an outside file linked in. Returns counts.
    """
    counts = {"dirs": 0, "files": 0, "skipped": 0}
    for _root, dirnames, filenames, dirfd in os.fwalk(
        ".", dir_fd=top_fd, follow_symlinks=False
    ):
        for name in dirnames + filenames:
            if max_entries is not None and sum(counts.values()) >= max_entries:
                raise HelperError("project_too_large", f"more than {max_entries} entries")
            try:
                lst = os.stat(name, dir_fd=dirfd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            is_dir = stat.S_ISDIR(lst.st_mode)
            if not (is_dir or stat.S_ISREG(lst.st_mode)) or not _owner_allowed(
                cfg, lst.st_uid
            ):
                counts["skipped"] += 1
                continue
            if not is_dir and lst.st_nlink > 1:
                counts["skipped"] += 1
                continue
            try:
                fd = os.open(name, _DIR_FLAGS if is_dir else _FILE_FLAGS, dir_fd=dirfd)
            except OSError:
                counts["skipped"] += 1  # swapped for a symlink or removed
                continue
            try:
                st = os.fstat(fd)
                if (st.st_dev, st.st_ino) != (lst.st_dev, lst.st_ino):
                    counts["skipped"] += 1
                    continue
                if is_dir:
                    _label_dir(cfg, fd, gid)
                    counts["dirs"] += 1
                else:
                    _label_file(cfg, fd, gid, st.st_mode)
                    counts["files"] += 1
            finally:
                os.close(fd)
    return counts


def ensure_project(
    cfg: Config,
    state: State,
    *,
    project_id: int,
    gid: int,
    owner: str,
    slug: str,
    relabel_tree: bool,
    active_project_ids: set[int],
) -> dict:
    """Record ``project_id -> (gid, path)`` once, create its group, label its dir."""
    _check_gid(cfg, gid)
    with state.locked() as data:
        fd, path = open_project_dir(cfg, owner, slug)
        try:
            record = data["projects"].get(str(project_id))
            if record is not None and (record.get("gid"), record.get("path")) != (gid, path):
                raise HelperError("project_mapping_mismatch", str(project_id))
            for other_id, other in data["projects"].items():
                if other_id != str(project_id) and (
                    other["gid"] == gid or other["path"] == path
                ):
                    raise HelperError("gid_or_path_taken", f"by project {other_id}")
            if relabel_tree and project_id in active_project_ids:
                raise HelperError("project_has_active_session", str(project_id))
            _ensure_group(cfg, project_id, gid)
            _label_dir(cfg, fd, gid)
            done = bool(record and record.get("relabelled"))
            data["projects"][str(project_id)] = {
                "gid": gid, "path": path, "relabelled": done, "folder": identity(fd),
            }  # fmt: skip
        except BaseException:
            os.close(fd)
            raise
    # The tree walk runs OUTSIDE the global state lock, so cancel/kill_all for
    # other projects never wait behind it (review M4). It runs once per
    # project; later files inherit the group (setgid) and the default ACL.
    try:
        if not relabel_tree:
            return {"path": path, "group": group_name(project_id)}
        if done:
            return {"path": path, "group": group_name(project_id), "relabel": "already_done"}
        counts = relabel(cfg, fd, gid, max_entries=cfg.caps.max_relabel_entries)
    finally:
        os.close(fd)
    with state.locked() as data:
        data["projects"][str(project_id)]["relabelled"] = True
    return {"path": path, "group": group_name(project_id), **counts}
