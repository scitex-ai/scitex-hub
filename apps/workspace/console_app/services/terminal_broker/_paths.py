"""Broker-side data-dir paths used by terminal_broker handlers.

Defined here, not re-imported from ``apps/workspace/console_app/views/
terminal/config``, because the views.terminal.config module gets a
sys.modules stub installed by
``tests/apps/console_app/views/terminal/test_execution.py`` (sibling
tests leave that stub in place across the whole session). A function-
local import of ``USER_DATA_ROOT`` from views/terminal/config in
``_handlers_shared.handle_spawn_shared`` therefore hit ImportError under
test once PR #275 introduced it (caught by lead's pytest-matrix verify
on 2026-06-13 → develop hotfix PR #276).

The value is ``config.data_roots.users_data_root``, the one source every
reader shares: ``settings.USER_DATA_ROOT`` (env
``SCITEX_HUB_USER_DATA_ROOT``) when set, else ``<BASE_DIR>/data/users``
(``/app/data/users`` in the images, whose ``BASE_DIR`` is ``/app``).
"""

from pathlib import Path

from config.data_roots import users_data_root


def broker_user_data_root() -> Path:
    """Return this process's view of the users data root."""
    return users_data_root()


def alloc_script_dir() -> Path:
    """Where the broker writes an allocation's start script for ``sbatch``
    (which reads it here, in this process's view): ``.cache/alloc-scripts``
    beside the users root, so it moves with the data folder."""
    return users_data_root().parent / ".cache" / "alloc-scripts"
