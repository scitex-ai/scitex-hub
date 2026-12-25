"""POSIX ACLs as the kernel's xattr blobs, set on already-opened fds.

``setfacl`` works by path, and a path can be swapped for a symlink between
check and use. Writing ``system.posix_acl_access`` / ``_default`` on an fd
opened with ``O_NOFOLLOW`` cannot be redirected that way.

Blob format (linux/posix_acl_xattr.h): ``u32 version=2`` followed by
``(u16 tag, u16 perm, u32 id)`` entries sorted by tag, then by id.
"""

from __future__ import annotations

import os
import struct

VERSION = 2
UNDEFINED_ID = 0xFFFFFFFF
USER_OBJ, USER, GROUP_OBJ, GROUP, MASK, OTHER = 0x01, 0x02, 0x04, 0x08, 0x10, 0x20

ACCESS = "system.posix_acl_access"
DEFAULT = "system.posix_acl_default"


def encode(owner: int, named_user: tuple[int, int], group: int, other: int) -> bytes:
    """``u::owner, u:<uid>:perm, g::group, m::(perm|group), o::other`` as a blob.

    Permissions are 3-bit rwx values. The mask covers the named user and the
    owning group, so neither is silently reduced.
    """
    uid, uperm = named_user
    for perm in (owner, uperm, group, other):
        if not 0 <= perm <= 7:
            raise ValueError("permission must be 0..7")
    entries = [
        (USER_OBJ, owner, UNDEFINED_ID),
        (USER, uperm, uid),
        (GROUP_OBJ, group, UNDEFINED_ID),
        (MASK, uperm | group, UNDEFINED_ID),
        (OTHER, other, UNDEFINED_ID),
    ]
    blob = struct.pack("<I", VERSION)
    for tag, perm, ident in entries:
        blob += struct.pack("<HHI", tag, perm, ident)
    return blob


def decode(blob: bytes) -> list[tuple[int, int, int]]:
    (version,) = struct.unpack_from("<I", blob)
    if version != VERSION or (len(blob) - 4) % 8:
        raise ValueError("not a POSIX ACL xattr")
    return [
        struct.unpack_from("<HHI", blob, 4 + 8 * i) for i in range((len(blob) - 4) // 8)
    ]


def set_on_fd(fd: int, name: str, blob: bytes) -> None:
    os.setxattr(fd, name, blob)
