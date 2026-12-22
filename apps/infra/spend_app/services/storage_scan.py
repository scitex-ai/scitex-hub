"""How much storage a user OWNS — the one measurement the quota enforces.

Measured root: the user's workspace jail ``data/users/<username>/`` (projects
under ``proj/`` plus the home the terminal and the Files app write to). The
quota gate (:func:`gate.check_storage_quota`), Spend controls and the profile
page all read this figure, so what is shown is what is enforced.

What does NOT count (platform-owned, or counted elsewhere):

* **symlinks are never followed.** A link to a shared image, a shared cache or
  another tree costs the user nothing; the link itself is a few bytes and is
  ignored. (Following them let one ``ln -s`` to a platform SIF fill a quota.)
* **hard links count once.** The same inode reached by two names is one file.
* **platform-owned directories** named in
  ``config/settings/quotas.py`` ``STORAGE_PLATFORM_OWNED_DIRS`` (the Apptainer /
  Singularity image caches the runtime fills when it pulls the shared images),
  relative to the workspace root.
* backup snapshots and per-user container builds live outside the root
  (``$BASE_DIR/backups``, ``MEDIA_ROOT/user_containers``); the latter has its
  own ceiling, ``USER_CONTAINER_MAX_SIZE_GB``.
"""

from __future__ import annotations

import os
from pathlib import Path

from django.conf import settings


def _root_for(username) -> str:
    base = os.path.normpath(os.path.join(settings.BASE_DIR, "data", "users"))
    if not isinstance(username, str) or not username or "\x00" in username:
        raise ValueError("username does not name a directory under data/users")
    root = os.path.normpath(os.path.join(base, username))
    if os.path.dirname(root) != base or not root.startswith(base + os.sep):
        raise ValueError("username does not name a directory under data/users")
    return root


def workspace_root(user) -> Path:
    """``data/users/<username>/`` — the tree the user can write.

    The username must name exactly one directory under ``data/users``; any
    other shape (empty, a separator, ``..``) is refused rather than scanned —
    an empty one would otherwise name ``data/users`` itself, every user's tree.

    An organisation's service account owns its organisation's tree instead,
    ``data/organizations/<org>/`` (its Workspace's home), so the storage its
    plan pays for is the organisation's projects.
    """
    from apps.infra.organizations_app.service_account import organization_of

    org = organization_of(user)
    if org is not None:
        from apps.infra.project_app.services.filesystem.paths import (
            get_org_base_path,
        )

        return get_org_base_path(org).parent
    return Path(_root_for(user.username))


def username_names_a_workspace(username) -> bool:
    """True when ``username`` passes :func:`workspace_root`'s shape check.

    For per-user loops that must skip such an account instead of stopping.
    """
    try:
        _root_for(username)
    except ValueError:
        return False
    return True


def platform_owned_dirs() -> tuple[str, ...]:
    from config.settings.quotas import STORAGE_PLATFORM_OWNED_DIRS

    return tuple(STORAGE_PLATFORM_OWNED_DIRS)


def tree_bytes(root: Path, *, skip: tuple[str, ...] = ()) -> int:
    """Bytes of the regular files under ``root``.

    Never follows symlinks, counts each inode once, and skips the ``skip``
    paths (relative to ``root``). An unreadable entry is skipped, not fatal.
    """
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        return 0
    skipped = {os.path.normpath(os.path.join(root, s)) for s in skip}
    seen: set[tuple[int, int]] = set()
    total = 0
    stack = [str(root)]
    while stack:
        directory = stack.pop()
        try:
            entries = list(os.scandir(directory))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if os.path.normpath(entry.path) not in skipped:
                        stack.append(entry.path)
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if st.st_nlink > 1:
                key = (st.st_dev, st.st_ino)
                if key in seen:
                    continue
                seen.add(key)
            total += st.st_size
    return total


def user_storage_bytes(user) -> int:
    """The bytes ``user`` owns, as the storage quota counts them."""
    return tree_bytes(workspace_root(user), skip=platform_owned_dirs())


__all__ = [
    "platform_owned_dirs",
    "tree_bytes",
    "user_storage_bytes",
    "username_names_a_workspace",
    "workspace_root",
]
