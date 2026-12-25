"""Hub Python processes never run as root over the app user's shared state.

WHY THIS EXISTS (prod release 14, 2026-12-17). ``scitex_logging`` opens a daily
file ``$SCITEX_DIR/logging/runtime/scitex-YYYY-MM-DD.log`` when it is imported.
In the prod django container ``SCITEX_DIR=/app/.scitex`` is the shared
``scitex_config_volume``, owned by ``scitex`` (uid 1000), and every service
process runs as ``scitex``: root-init.sh / image-runtime.sh end in
``exec gosu scitex``. But the container's default user is root, so a bare
``docker exec <django> python manage.py ...`` runs as ROOT. When such a process
is the first one of the day to import ``scitex_logging``, it creates that day's
file ``root:root 0644``. The next django boot then dies at import with
``PermissionError`` and crash-loops: 5.5 minutes of prod downtime at release 14
attempt 1. ``make status`` (deployment/host-setup/checks/check-services.sh,
check-migrations.sh, check-db-modules.sh) and scripts/deploy/rebuild.sh are
in-repo examples of such root execs; ad-hoc operator commands are others.

THE RULE. A root process whose ``SCITEX_DIR`` belongs to another user is
re-executed, unchanged, as that user through ``gosu`` - the same drop
root-init.sh performs - BEFORE anything imports ``scitex_logging``. So no file
under the shared state is ever created by root, whoever runs the command.

Where root owns ``SCITEX_DIR`` (the dev container, CI) or it does not exist,
nothing changes. Any other uid is left alone.

THE LIMIT. This runs in hub entry points (it is called from
``config/__init__.py``, which every manage.py command, ASGI/WSGI server and
``celery -A config`` imports before Django settings). A root
``python -c "import scitex_logging"`` that never imports ``config`` is not
covered; that belongs in scitex-logging itself.
"""

from __future__ import annotations

import os
import pwd
import shutil
import sys
from pathlib import Path

__all__ = ["app_user_owning", "gosu_argv", "run_as_app_user"]


def _scitex_dir() -> Path:
    # The same resolution scitex_logging uses for its runtime directory.
    configured = os.environ.get("SCITEX_DIR")
    return Path(configured).expanduser() if configured else Path.home() / ".scitex"


def app_user_owning(scitex_dir: Path, euid: int) -> str | None:
    """Name of the user this process must become, or None to stay as it is.

    Parameters
    ----------
    scitex_dir : Path
        The shared SciTeX state directory (``$SCITEX_DIR``).
    euid : int
        The effective uid of the current process.

    Returns
    -------
    str | None
        The owner's user name when ``euid`` is root and ``scitex_dir`` belongs
        to another uid; otherwise None.

    Raises
    ------
    RuntimeError
        The owner uid has no passwd entry, so there is no account to drop to.
    """
    if euid != 0:
        return None
    try:
        owner = scitex_dir.stat().st_uid
    except FileNotFoundError:
        return None
    if owner == 0:
        return None
    try:
        return pwd.getpwuid(owner).pw_name
    except KeyError:
        raise RuntimeError(
            f"{scitex_dir} belongs to uid {owner}, which has no account here; "
            "refusing to run as root over it (a root process would leave "
            "root-owned files the app user cannot open)."
        ) from None


def gosu_argv(user: str, orig_argv: list[str], executable: str) -> list[str]:
    """The command line that re-runs this exact interpreter command as ``user``.

    ``sys.orig_argv`` keeps the whole original command (``-c`` code, ``-m``
    module, interpreter flags), so the re-executed process is the same command;
    only the interpreter path is made absolute.
    """
    return ["gosu", user, executable, *orig_argv[1:]]


def run_as_app_user() -> None:
    """Re-execute as the owner of ``$SCITEX_DIR`` when running as root over it.

    Returns normally when no change of user is needed; otherwise replaces the
    process and does not return.
    """
    user = app_user_owning(_scitex_dir(), os.geteuid())
    if user is None:
        return
    gosu = shutil.which("gosu")
    if gosu is None:
        raise RuntimeError(
            f"running as root over {_scitex_dir()} (owned by {user}) and gosu "
            f"is not installed to drop to {user}; run as {user} instead "
            f"(docker exec -u {user} ...)."
        )
    sys.stderr.write(
        f"scitex-hub: root over {_scitex_dir()} (owned by {user}); "
        f"re-running as {user} so no file in it becomes root-owned "
        f"(docker exec -u {user} skips this step)\n"
    )
    sys.stdout.flush()
    sys.stderr.flush()
    argv = gosu_argv(user, list(sys.orig_argv), sys.executable)
    os.execv(gosu, argv)
