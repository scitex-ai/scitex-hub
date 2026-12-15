"""Connect to a session's Jupyter socket only if it is still that session's own (review H1).

The session's ``run/`` directory is writable by the job uid, so a notebook can
replace ``run/jupyter.sock`` with a symlink to any socket the hub can open
(``docker.sock``, munge, the helper). A plain ``connect(path)`` would follow
it. So the path is opened with ``O_PATH|O_NOFOLLOW``; it must be a socket
owned by the session uid; and the connect goes through ``/proc/self/fd/N``,
which reaches exactly the inode that was checked (no swap between check and
use).

A socket owned by the session uid can only be one that uid created itself,
so even if a parent directory was swapped, it never leads to someone else's
service.
"""

from __future__ import annotations

import contextlib
import os
import socket
import stat

_FLAGS = os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC


class UnsafeSocket(OSError):
    """The path is not the session's own socket; nothing was connected."""


@contextlib.contextmanager
def session_socket_path(path: str, expected_uid: int):
    """Yield a ``/proc/self/fd/N`` path for the verified socket inode.

    For clients that take a path (httpx ``uds=``, websockets ``unix_connect``).
    The fd stays open, and the path valid, until the ``with`` block ends.
    """
    try:
        fd = os.open(path, _FLAGS)
    except OSError as exc:
        raise UnsafeSocket(
            exc.errno, f"cannot open session socket: {exc.strerror}"
        ) from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISSOCK(st.st_mode):
            raise UnsafeSocket(0, "session socket path is not a socket")
        if st.st_uid != expected_uid:
            raise UnsafeSocket(0, "session socket is not owned by the session uid")
        yield f"/proc/self/fd/{fd}"
    finally:
        os.close(fd)


def open_session_socket(
    path: str, expected_uid: int, timeout: float | None = None
) -> socket.socket:
    """A connected AF_UNIX socket to the verified session socket, or :class:`UnsafeSocket`."""
    with session_socket_path(path, expected_uid) as fd_path:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        if timeout is not None:
            sock.settimeout(timeout)
        try:
            sock.connect(fd_path)
        except OSError:
            sock.close()
            raise
        return sock
