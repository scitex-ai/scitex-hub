#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Finish a project's creation after the user has landed on it.

A "Minimal" project took 21 s to create on dev (2026-12-15), about half of it
the starter analysis that draws the sample figure and records its claims. The
user waited on a frozen form for a step nothing on the next page needs.

The creation view now hands such a last step to :func:`finish_setup`. The
project stays ``preparing`` (project_readiness) until the step has ended, so
apps opened meanwhile show "Preparing your project" and continue by themselves
(middleware_preparing); the next-steps page says "almost ready" and reloads.
The project is marked ready when the step ends, worked or not: the step never
fails a creation, and a worker restart mid-step is covered by
``project_readiness.PREPARING_GIVES_UP_AFTER``.

``PROJECT_SETUP_IN_BACKGROUND`` (on by default, off under
``SCITEX_HUB_TEST_MODE``) runs the step in a thread; off, it runs before
:func:`finish_setup` returns, as creation did before.
"""

from __future__ import annotations

import logging
import shutil
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from django.conf import settings
from django.db import connections, transaction

from .project_readiness import mark_ready

logger = logging.getLogger(__name__)

_running: list[threading.Thread] = []
_running_lock = threading.Lock()


def _run_then_mark_ready(
    project, step: Callable[[], object], project_dir: Optional[Path] = None
) -> None:
    try:
        step()
    except Exception:  # noqa: BLE001 - a finishing step never fails a creation
        logger.exception("Finishing the setup of project %s failed", project.pk)
    finally:
        mark_ready(project)
        _discard_if_deleted_meanwhile(project, project_dir)


def _discard_if_deleted_meanwhile(project, project_dir: Optional[Path]) -> None:
    """Remove what the step wrote for a project deleted while it ran.

    A user who deletes the project, or the whole account, seconds after
    creating it removes the files before the step has finished; the step then
    writes its outputs again (seen on dev 2026-12-16: an account deleted 8 s
    after its first project kept a data directory). With the row gone the
    tree goes; with the owner's account gone too, every per-user directory
    the account deletion removes goes again.
    """
    if project_dir is None or project.pk is None:
        return
    if type(project).objects.filter(pk=project.pk).exists():
        return
    project_dir = Path(project_dir)
    if project_dir.is_symlink() or project_dir.is_file():
        project_dir.unlink(missing_ok=True)
    elif project_dir.exists():
        shutil.rmtree(project_dir, ignore_errors=True)
    owner_id = project.owner_id
    from django.contrib.auth import get_user_model

    if get_user_model().objects.filter(pk=owner_id).exists():
        return
    from apps.infra.accounts_app.services.account_deletion import (
        remove_user_artifact_dirs,
    )

    # The creation set ``owner`` from the request's user, so the instance
    # still holds it after the row is gone.
    username = project.owner.username
    removed = remove_user_artifact_dirs(username, owner_id)
    logger.info(
        "Project %s and its owner were deleted while its setup ran; removed %s",
        project.pk,
        removed,
    )


def _thread_main(project, step, project_dir=None) -> None:
    try:
        _run_then_mark_ready(project, step, project_dir)
    finally:
        # This thread opened its own database connections; leave none behind.
        connections.close_all()
        with _running_lock:
            current = threading.current_thread()
            if current in _running:
                _running.remove(current)


def _start_thread(project, step, project_dir=None) -> None:
    thread = threading.Thread(
        target=_thread_main,
        args=(project, step, project_dir),
        name=f"project-setup-{project.pk}",
        daemon=True,
    )
    with _running_lock:
        _running.append(thread)
    thread.start()


def finish_setup(
    project,
    step: Optional[Callable[[], object]],
    project_dir: Optional[Path] = None,
) -> None:
    """Run the creation's last ``step``, then mark ``project`` ready.

    With no ``step`` the project is ready at once. In the background the
    thread starts once the current transaction has committed, so it never
    acts on a row other requests cannot see yet. ``project_dir`` is the
    project's working tree: if the project is deleted while the step runs,
    what the step wrote there is removed when it ends.
    """
    if step is None:
        mark_ready(project)
        return
    if not getattr(settings, "PROJECT_SETUP_IN_BACKGROUND", True):
        _run_then_mark_ready(project, step, project_dir)
        return
    transaction.on_commit(lambda: _start_thread(project, step, project_dir))


def wait_for_background_setup(timeout: float = 300.0) -> bool:
    """Wait until every background step has ended; True when none is left.

    For tests and orderly shutdowns; requests never wait on it.
    """
    deadline = time.monotonic() + timeout
    while True:
        with _running_lock:
            pending = list(_running)
        if not pending:
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        pending[0].join(remaining)


# EOF
