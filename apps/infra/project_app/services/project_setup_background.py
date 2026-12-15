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
import threading
import time
from typing import Callable, Optional

from django.conf import settings
from django.db import connections, transaction

from .project_readiness import mark_ready

logger = logging.getLogger(__name__)

_running: list[threading.Thread] = []
_running_lock = threading.Lock()


def _run_then_mark_ready(project, step: Callable[[], object]) -> None:
    try:
        step()
    except Exception:  # noqa: BLE001 - a finishing step never fails a creation
        logger.exception("Finishing the setup of project %s failed", project.pk)
    finally:
        mark_ready(project)


def _thread_main(project, step) -> None:
    try:
        _run_then_mark_ready(project, step)
    finally:
        # This thread opened its own database connections; leave none behind.
        connections.close_all()
        with _running_lock:
            current = threading.current_thread()
            if current in _running:
                _running.remove(current)


def _start_thread(project, step) -> None:
    thread = threading.Thread(
        target=_thread_main,
        args=(project, step),
        name=f"project-setup-{project.pk}",
        daemon=True,
    )
    with _running_lock:
        _running.append(thread)
    thread.start()


def finish_setup(project, step: Optional[Callable[[], object]]) -> None:
    """Run the creation's last ``step``, then mark ``project`` ready.

    With no ``step`` the project is ready at once. In the background the
    thread starts once the current transaction has committed, so it never
    acts on a row other requests cannot see yet.
    """
    if step is None:
        mark_ready(project)
        return
    if not getattr(settings, "PROJECT_SETUP_IN_BACKGROUND", True):
        _run_then_mark_ready(project, step)
        return
    transaction.on_commit(lambda: _start_thread(project, step))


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
