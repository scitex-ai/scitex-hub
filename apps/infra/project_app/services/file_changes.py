"""Changes to a project's files, announced to its open Files panes as they happen.

Operator, 2026-12-21: 「ai が何かしたときに feedback が欲しいです。少なくとも
file tree と recent files のところが反応するようにしたい」. When the AI pane,
or any agent calling the API / hosted MCP, changes project files, the left
file tree and the "Recent" feed refresh and mark what changed, and who did it.

One mechanism for every app, so no app writes glue (ADR-0005, Rule 2):

* :func:`recorded` wraps a piece of work that may write anywhere in the
  project (an assistant step, an API call). It compares the project's files
  before and after (:func:`snapshot`, :func:`changes_between`) and announces
  what was created, modified or deleted, whichever code wrote it.
* :func:`publish` sends one message per batch to the project's channel group
  (:func:`group_name`); ``RepoMonitorConsumer`` (``/ws/project/repo-monitor/``)
  forwards each change as an ``fs_event`` carrying ``actor`` and ``source``.

Announcing is best effort: a failure is logged and never fails the work it
describes. Writes nobody announced (a shell, git) still reach the pane through
the consumer's inotify watcher, without an actor.
"""

from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

#: Who changed the files: an AI (the pane, an API/MCP agent) or the person.
ACTOR_AGENT = "agent"
ACTOR_USER = "user"

#: Directories never compared: VCS metadata and tool caches (the Files pane
#: does not list them either).
SKIPPED_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
    }
)
#: A tree with more files than this is not compared (no announcement; the
#: inotify watcher still refreshes the pane): the comparison must stay cheap.
MAX_FILES = 20_000
#: The most changes one announcement carries; the pane refreshes anyway.
MAX_ANNOUNCED = 200
#: Verbs of operations and tools that only read: no comparison around them
#: (each comparison walks the project tree twice). Kept to the plain reads: a
#: writer taken for a read would lose its feedback, an extra walk only time.
READ_VERBS = frozenset(
    {
        "list",
        "get",
        "read",
        "search",
        "find",
        "describe",
        "inspect",
        "download",
        "tail",
        "diff",
        "status",
    }
)


def only_reads(name: str) -> bool:
    """Whether an operation id or tool name (``hub.files.list``,
    ``hub_files_get``) names an operation that only reads."""
    verb = name.replace(".", "_").rsplit("_", 1)[-1].casefold()
    return verb in READ_VERBS


@dataclass(frozen=True, order=True)
class FileChange:
    """One project-relative path and what happened to it."""

    path: str
    event: str  # "create" | "modify" | "delete"


Snapshot = dict[str, tuple[int, int]]


def group_name(project_id) -> str:
    """The channel group of one project's open Files panes."""
    return f"project_files_{project_id}"


def snapshot(root: Path, *, max_files: int = MAX_FILES) -> Snapshot | None:
    """``{relative path: (mtime_ns, size)}`` of the files under ``root``.

    ``None`` when ``root`` is not a directory or holds more than ``max_files``
    files. Skipped directories (:data:`SKIPPED_DIRS`) are not entered.
    """
    root = Path(root)
    if not root.is_dir():
        return None
    files: Snapshot = {}
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIPPED_DIRS]
        for name in names:
            full = os.path.join(base, name)
            try:
                stat = os.stat(full, follow_symlinks=False)
            except OSError:
                continue
            files[os.path.relpath(full, root).replace(os.sep, "/")] = (
                stat.st_mtime_ns,
                stat.st_size,
            )
            if len(files) > max_files:
                return None
    return files


def changes_between(before: Snapshot, after: Snapshot) -> list[FileChange]:
    """What happened between two snapshots of the same tree, sorted by path."""
    changes = [
        FileChange(path, "create" if path not in before else "modify")
        for path, stamp in after.items()
        if before.get(path) != stamp
    ]
    changes += [FileChange(path, "delete") for path in before if path not in after]
    return sorted(changes)


def message(changes: list[FileChange], *, actor: str, source: str = "") -> dict:
    """The channel-layer message announcing ``changes`` (see the consumer)."""
    return {
        "type": "file.changes",
        "actor": actor,
        "source": source,
        "timestamp": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "changes": [
            {"event": c.event, "path": c.path} for c in changes[:MAX_ANNOUNCED]
        ],
    }


def publish(project_id, changes: list[FileChange], *, actor: str, source: str = ""):
    """Announce ``changes`` to the project's open Files panes; never raises."""
    if not changes:
        return
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer

        layer = get_channel_layer()
        if layer is None:
            return
        async_to_sync(layer.group_send)(
            group_name(project_id), message(changes, actor=actor, source=source)
        )
    except Exception:  # noqa: BLE001 - feedback must never fail the work
        logger.exception("file changes of project %s not announced", project_id)


def project_root(project) -> Path | None:
    """The project's directory on this host, or ``None`` (remote, missing)."""
    try:
        from apps.infra.project_app.services.project_service_manager import (
            ProjectServiceManager,
        )

        root = ProjectServiceManager(project).get_project_path()
    except Exception:  # noqa: BLE001 - no local tree: nothing to compare
        return None
    return Path(root) if root else None


def in_user_home(project, user, root: Path | None = None) -> bool:
    """Whether ``project``'s folder is in ``user``'s home as their allocation sees it.

    The allocation's instance mounts only the user's home,
    ``data/users/<user>`` at ``/home/<user>``, so a project is there only
    when it is the user's own local project at ``data/users/<user>/proj/<slug>``
    (``/home/<user>/proj/<slug>``). Not an organisation's project
    (``data/organizations/<org>/proj/<slug>``), not a remote one (an SSHFS
    mount under ``/tmp``), not a collaborator's. Those run in the local
    ``apptainer exec``, which binds the folder at ``/workspace``.

    ``root`` is the folder already resolved by :func:`project_root`, if any.
    """
    if project is None or user is None or project.owner_id != user.pk:
        return False
    if project.is_org_owned or project.project_type != "local":
        return False
    from apps.infra.project_app.services.project_filesystem import (
        get_project_filesystem_manager,
    )

    root = root if root is not None else project_root(project)
    home = get_project_filesystem_manager(user).base_path / project.slug
    return root is not None and Path(root) == home


@contextmanager
def recorded(project, *, actor: str, source: str = ""):
    """Announce the files the wrapped work creates, modifies or deletes.

    Works for any writer (the Hub's file API, an app's own code, a
    subprocess): it compares the tree, not the calls. It yields a list that
    holds the changes once the work is done (empty when nothing was compared),
    so the caller can act on them (the pane lints the code a step wrote).
    """
    root = project_root(project) if project is not None else None
    before = snapshot(root) if root is not None else None
    changes: list[FileChange] = []
    try:
        yield changes
    finally:
        if before is not None:
            after = snapshot(root)
            if after is not None:
                changes.extend(changes_between(before, after))
                publish(project.pk, changes, actor=actor, source=source)


# EOF
