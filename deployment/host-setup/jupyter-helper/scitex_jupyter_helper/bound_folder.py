"""The folder a job shows is the very folder the helper checked.

The helper checks a folder of a person and hands SLURM its path; the job binds
the path later. In between the person could put a link, or another folder, in
its place, and the job would show what lies there. So the helper notes WHICH
folder it checked (device and inode, not a path), and the first command inside
the container compares it with the one that was really bound. A bind cannot be
exchanged from outside any more: what is compared is what the job has.
"""

from __future__ import annotations

import os
import re
import shlex

from .errors import HelperError

DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
#: As for a job with the wrong account: it does not hold what it should.
MISMATCH_EXIT = 90

_IDENTITY_RE = re.compile(r"[0-9]{1,20}:[0-9]{1,20}")

_CHECK = (
    '[ "$(/usr/bin/stat -c %d:%i -- "$1")" = "$2" ] || '
    '{ echo "scitex: ANOTHER FOLDER at $1, refusing to start"; '
    f"exit {MISMATCH_EXIT}; }}; "
    'shift 2; exec "$@"'
)


def identity(fd: int) -> str:
    """``device:inode`` of an open folder, as ``stat -c %d:%i`` prints it."""
    st = os.fstat(fd)
    return f"{st.st_dev}:{st.st_ino}"


def open_below(root, parts, error: str) -> int:
    """An open handle of ``root/parts...`` (*root*: a path or an open folder), step by step, never through a link;
    :class:`HelperError` with the word *error* when a step is no folder."""
    fd = os.dup(root) if isinstance(root, int) else os.open(root, DIR_FLAGS)
    for part in parts:
        try:
            nxt = os.open(part, DIR_FLAGS, dir_fd=fd)
        except OSError as exc:
            raise HelperError(error, f"{part}: {exc.strerror}") from None
        finally:
            os.close(fd)
        fd = nxt
    return fd


def first_command(target: str, folder: str) -> str:
    """What stands before the real command inside the container: it goes on only
    if *target* is the folder with the identity *folder*."""
    if not _IDENTITY_RE.fullmatch(folder):
        raise ValueError("a folder's identity must be device:inode")
    return f"/bin/sh -c {shlex.quote(_CHECK)} check {shlex.quote(target)} {folder}"
