"""Where the Hub keeps its users' and organisations' data: one source of truth.

Two views of the same folders exist and must not be mixed:

* **this process's view** (Django, Celery, the terminal broker), here:
  :func:`users_data_root` (``settings.USER_DATA_ROOT``, env
  ``SCITEX_HUB_USER_DATA_ROOT``) and :func:`orgs_data_root`
  (``settings.ORG_DATA_ROOT``, env ``SCITEX_HUB_ORG_DATA_ROOT``);
* **the compute nodes' view** (what a SLURM job binds):
  ``views.terminal.config.SLURM_USER_DATA_ROOT`` and ``SLURM_ORG_DATA_ROOT``.

In a container the two differ (``/app/data/users`` here, the host's path on
the nodes); on a bare host they are the same path. Neither names any
person's home: moving the data (operator ruling 2026-12-22, uid 3522) is a
change of these settings and of the mount, never of code. A person's folder
is ``<users root>/<username>``, an organisation's ``<orgs root>/<slug>``
(``services.user_data_access`` decides who may read and write them).

No ORM or app import here: ``views.terminal.config`` reads this at import
time, before or without the app registry.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Optional

from django.conf import settings


class UnsafeOwnerName(ValueError):
    """The name is not one folder below the data root, so it has no folder."""


def users_data_root() -> Path:
    """The folder holding ``<username>/`` for every person, as this process sees it.

    ``settings.USER_DATA_ROOT`` when configured, else ``<BASE_DIR>/data/users``.
    """
    configured = getattr(settings, "USER_DATA_ROOT", None)
    if configured:
        return Path(configured)
    return Path(settings.BASE_DIR) / "data" / "users"


def orgs_data_root() -> Path:
    """The folder holding ``<slug>/`` for every organisation, as this process sees it.

    ``settings.ORG_DATA_ROOT`` when configured, else ``organizations`` beside
    :func:`users_data_root`.
    """
    configured = getattr(settings, "ORG_DATA_ROOT", None)
    if configured:
        return Path(configured)
    return users_data_root().parent / "organizations"


def remote_projects_root() -> Path:
    """Where projects on somebody's own server are mounted, one folder a person."""
    configured = getattr(settings, "SCITEX_REMOTE_MOUNT_BASE", None)
    return Path(configured or "/tmp/scitex_remote")


def own_remote_root(make: bool = False) -> Optional[Path]:
    """:func:`remote_projects_root` if it is the Hub's own folder, else ``None``.

    It is a real folder of this process's account, and only that account writes to
    it. ``make`` makes it so.
    """
    root = remote_projects_root()
    try:
        if make:
            root.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.mkdir(root, 0o700)
            except FileExistsError:
                pass
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        folder = os.open(root, flags)
    except OSError:
        return None
    try:
        if os.fstat(folder).st_uid != os.geteuid():
            return None
        if make:
            os.fchmod(folder, 0o700)
        mode = os.fstat(folder).st_mode
        return None if mode & (stat.S_IWGRP | stat.S_IWOTH) else root
    finally:
        os.close(folder)


def project_roots() -> tuple[Path, ...]:
    """Every folder that projects lie below, as this process sees it.

    ``settings.PROJECTS_ALSO_IN`` names more of them; the tests put their
    temporary folder there.
    """
    also = getattr(settings, "PROJECTS_ALSO_IN", ())
    remote = own_remote_root()
    return (
        users_data_root(),
        orgs_data_root(),
        # Some projects are made below these two whatever the settings say.
        Path(settings.BASE_DIR) / "data" / "users",
        Path(settings.BASE_DIR) / "data" / "organizations",
        *([remote] if remote else []),
        *map(Path, also),
    )


def owner_folder(root: Path, name: str) -> Path:
    """``root/name``, refusing a name that is not exactly one folder below it.

    ``root / ""`` and ``root / "."`` are the root itself, which holds
    everyone's data, and ``..`` or an absolute name leaves it. Dev had an
    account with an empty username (found 2026-12-22), whose own folder was
    therefore everyone's.
    """
    if (
        not isinstance(name, str)
        or name in {"", ".", ".."}
        or name != name.strip()
        or "/" in name
        or "\0" in name
    ):
        raise UnsafeOwnerName(f"{name!r} cannot name an owner's data folder")
    return root / name


def user_data_dir(username: str) -> Path:
    """A person's own folder (``/home/<user>`` in their Workspace).

    Raises :class:`UnsafeOwnerName` for a name that is not one folder."""
    return owner_folder(users_data_root(), username)


def org_data_dir(slug: str) -> Path:
    """An organisation's own folder (``/home/<org>`` in its Workspace).

    Raises :class:`UnsafeOwnerName` for a name that is not one folder."""
    return owner_folder(orgs_data_root(), slug)


# EOF
