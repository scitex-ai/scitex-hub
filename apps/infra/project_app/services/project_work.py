"""Whether work is running in a project, so that nobody clears it away meanwhile.

Whoever works in a project's files for the Hub holds the project's lock together
with others (:func:`working`): a request that writes, a step of the AI pane, a
compile, a job, a workflow. "Start over" needs it alone (:func:`alone`) and does
nothing when it cannot have it. The system frees the lock when a process ends,
so nothing can stay "running" after a crash, and all processes of the Hub on one
machine see it.

Not seen here: what the owner runs in their own terminal or Workspace.

The locks lie in :data:`FOLDER` of the users' data (:func:`folder_of`), next to
what "Start over" took away. No project, no user's folder and no Workspace
contains it; it is the Hub's own and closed to everyone else (0700).
"""

from __future__ import annotations

import fcntl
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from config.data_roots import users_data_root

logger = logging.getLogger(__name__)

#: A name no account can have (a username starts with a letter or a digit), on
#: the one volume that the web and the worker containers share and keep.
FOLDER = ".start-over"
#: A job still waiting after this long was lost, not queued.
_QUEUED_AT_MOST = timedelta(days=1)


class ProjectBusy(Exception):
    """Work of the project is running, so nothing was done."""


def enabled() -> bool:
    return bool(getattr(settings, "SCITEX_HUB_PROJECT_START_OVER_ENABLED", False))


def base() -> Path:
    return users_data_root() / FOLDER


def folder_of(project_id: int) -> Path:
    """The Hub's own folder for one project (it may not exist)."""
    return base() / str(int(project_id))


def _lock(project_id: int, how: int) -> int:
    """The project's lock, taken; closing it (or the end of the process) frees it."""
    folder = folder_of(project_id)
    for path in (base(), folder):
        path.mkdir(mode=0o700, exist_ok=True)
    flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open(folder / "lock", flags, 0o600)
    try:
        fcntl.flock(fd, how)
    except BaseException:
        os.close(fd)
        raise
    return fd


@contextmanager
def working(project) -> Iterator[None]:
    """Hold *project* as being worked on; it waits while "Start over" runs.

    Without a project, or where the feature is off, this does nothing. A lock
    that cannot be made is logged and does not stop the work: "Start over" needs
    the same file and refuses then.
    """
    if project is None or not enabled():
        yield
        return
    try:
        fd = _lock(project.pk, fcntl.LOCK_SH)
    except OSError:
        logger.exception("project %s cannot be held as being worked on", project.pk)
        yield
        return
    try:
        yield
    finally:
        os.close(fd)


@contextmanager
def alone(project_id: int) -> Iterator[None]:
    """Nobody else works in the project; :class:`ProjectBusy` when somebody does."""
    if _queued(project_id):
        raise ProjectBusy
    try:
        fd = _lock(project_id, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise ProjectBusy from None
    try:
        yield
    finally:
        os.close(fd)


def _queued(project_id: int) -> bool:
    """A job or workflow of the project waits for a worker."""
    from apps.infra.platform_app.models import PlatformJob

    from ..models import WorkflowRun

    since = timezone.now() - _QUEUED_AT_MOST
    return (
        PlatformJob.objects.filter(
            project_id=project_id,
            status=PlatformJob.Status.QUEUED,
            created_at__gte=since,
        ).exists()
        or WorkflowRun.objects.filter(
            workflow__project_id=project_id, status="queued", created_at__gte=since
        ).exists()
    )


# EOF
