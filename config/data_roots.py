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

from pathlib import Path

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


def user_data_dir(username: str) -> Path:
    """A person's own folder (``/home/<user>`` in their Workspace)."""
    return users_data_root() / username


def org_data_dir(slug: str) -> Path:
    """An organisation's own folder (``/home/<org>`` in its Workspace)."""
    return orgs_data_root() / slug


# EOF
