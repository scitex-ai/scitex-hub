"""Move files between two folders so that nothing is lost or overwritten.

The programs of a project's owner can change the project while the Hub works in
it, and the Hub may run as root. So every folder is opened from a known one,
name by name, without following links (:func:`open_folder`), and each step
works on those open folders: a link put in the way is an error, not a detour.

* :func:`move` moves one entry. A link is moved as a link. The new name must be
  free (``FileExistsError``).
* Inside one file system this is one step of the system: the entry is at the
  old place or at the new one. Across file systems the entry is copied under a
  temporary name first and gets its real name when the copy is whole; the
  original goes last. A failure leaves the original.
"""

from __future__ import annotations

import ctypes
import errno
import logging
import os
import re
import shutil
import stat
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

logger = logging.getLogger(__name__)

_FOLDER = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_NEW = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
_RENAME_NOREPLACE = 1
_LEFTOVER = re.compile(r"\.moving-[0-9a-f]{32}")
_libc = ctypes.CDLL(None, use_errno=True)


@contextmanager
def open_folder(start: Path | int, names=()) -> Iterator[int]:
    """The folder *names* below *start*, open; ``OSError`` when one is a link."""
    flags = _FOLDER
    fd = os.dup(start) if isinstance(start, int) else os.open(start, flags)
    try:
        for name in names:
            below = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = below
        yield fd
    finally:
        os.close(fd)


def look(folder: int, name: str) -> os.stat_result | None:
    """What *name* is, a link as a link; ``None`` when there is nothing."""
    try:
        return os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return None


def is_folder(folder: int, name: str) -> bool:
    """Whether *name* is a real folder (not a link to one)."""
    found = look(folder, name)
    return found is not None and stat.S_ISDIR(found.st_mode)


def drop_leftover(folder: int, name: str) -> bool:
    """Remove *name* when it is the half of a copy that was cut off.

    The whole of it lies at the other end, under its own name.
    """
    if not _LEFTOVER.fullmatch(name):
        return False
    _remove(folder, name)
    return True


def may(folder: int, name: str, mode: int) -> bool:
    """Whether this process may open *name* that way (``os.R_OK | os.X_OK`` ...)."""
    return os.access(name, mode, dir_fd=folder, effective_ids=True)


def not_ours_to_empty(folder: int, name: str) -> bool:
    """A real folder in which this process may not remove anything, nor make it so."""
    info = look(folder, name)
    if info is None or not stat.S_ISDIR(info.st_mode):
        return False
    return info.st_uid != os.geteuid() and not may(folder, name, os.W_OK | os.X_OK)


def make_folder_like(source: int, name: str, target: int) -> None:
    """An empty folder *name* in *target*, with the rights of the one in *source*.

    Its owner may always write in it, or nothing could be put there.
    """
    if look(target, name) is None:
        os.mkdir(name, 0o700, dir_fd=target)
        with open_folder(target, [name]) as made:
            info = look(source, name)
            _same_rights(made, info)
            os.chmod(made, stat.S_IMODE(info.st_mode) | 0o700)


def move(source: int, name: str, target: int, new_name: str = "") -> None:
    """Move the entry *name* of *source* into *target*; never onto something."""
    new_name = new_name or name
    try:
        _rename(source, name, target, new_name)
    except OSError as problem:
        if problem.errno != errno.EXDEV:
            raise
        _move_by_copy(source, name, target, new_name)


def _rename(source: int, name: str, target: int, new_name: str) -> None:
    done = _libc.renameat2(
        source, os.fsencode(name), target, os.fsencode(new_name), _RENAME_NOREPLACE
    )
    if done == 0:
        return
    code = ctypes.get_errno()
    if code not in (errno.EINVAL, errno.ENOSYS):
        raise OSError(
            code, os.strerror(code), new_name if code == errno.EEXIST else name
        )
    # This file system has no "only when the name is free" (NFS): look first.
    if look(target, new_name) is not None:
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), new_name)
    os.rename(name, new_name, src_dir_fd=source, dst_dir_fd=target)


def _move_by_copy(source: int, name: str, target: int, new_name: str) -> None:
    unfinished = f".moving-{uuid.uuid4().hex}"
    try:
        _copy(source, name, target, unfinished)
        _rename(target, unfinished, target, new_name)
    except BaseException:
        _remove(target, unfinished)
        raise
    # Both are whole now. Take the original out of sight in one step, so that a
    # half-removed one never looks like the real thing.
    try:
        _rename(source, name, source, unfinished)
    except OSError:
        _remove(target, new_name)
        raise
    try:
        _remove(source, unfinished)
    except OSError:
        logger.exception("moved %s, but could not remove all of %s", name, unfinished)


def _copy(source: int, name: str, target: int, new_name: str) -> None:
    info = os.stat(name, dir_fd=source, follow_symlinks=False)
    if not_ours_to_empty(source, name):
        # The original could not be removed after the copy.
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), name)
    if stat.S_ISLNK(info.st_mode):
        os.symlink(os.readlink(name, dir_fd=source), new_name, dir_fd=target)
    elif stat.S_ISDIR(info.st_mode):
        os.mkdir(new_name, 0o700, dir_fd=target)
        with open_folder(source, [name]) as old, open_folder(target, [new_name]) as new:
            for child in os.listdir(old):
                _copy(old, child, new, child)
            _same_rights(new, info)
    elif stat.S_ISREG(info.st_mode):
        old, new = (
            os.open(name, _READ, dir_fd=source),
            os.open(new_name, _NEW, 0o600, dir_fd=target),
        )
        with open(old, "rb") as reading, open(new, "wb") as writing:
            shutil.copyfileobj(reading, writing, 1024 * 1024)
            writing.flush()
            os.fsync(writing.fileno())
            _same_rights(writing.fileno(), info)
            if os.fstat(writing.fileno()).st_size != os.fstat(old).st_size:
                raise OSError(errno.EIO, "changed while it was copied", name)
    else:
        raise OSError(errno.EINVAL, "neither a file, a folder nor a link", name)


def _same_rights(fd: int, info: os.stat_result) -> None:
    if os.geteuid() == 0:
        os.chown(fd, info.st_uid, info.st_gid)
    os.chmod(fd, stat.S_IMODE(info.st_mode))
    os.utime(fd, ns=(info.st_atime_ns, info.st_mtime_ns))


def _remove(folder: int, name: str) -> None:
    if is_folder(folder, name):
        with open_folder(folder, [name]) as inside:
            if os.fstat(inside).st_uid == os.geteuid():
                os.chmod(inside, 0o700)  # it may be read-only
            for child in os.listdir(inside):
                _remove(inside, child)
        os.rmdir(name, dir_fd=folder)
    elif look(folder, name) is not None:
        os.unlink(name, dir_fd=folder)


# EOF
