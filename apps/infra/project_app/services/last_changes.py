"""The last commit of every entry of one folder of a project."""

from __future__ import annotations

import logging
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from django.utils.timesince import timesince
from django.utils.translation import gettext as _

from apps.infra.project_app.services import project_git

from .project_history import has_history

logger = logging.getLogger(__name__)

#: Read at once; an entry not changed in so many commits is asked for by itself.
_COMMITS = 200
#: How long a page waits for all of it.
_SECONDS = 5.0
_START, _PART = "\x1e", "\x1f"
_FORMAT = f"--format={_START}%an{_PART}%ct{_PART}%h{_PART}%s"


def last_changes(root, names, folder: str = "") -> dict[str, dict]:
    """``name -> {author, time_ago, message, hash}`` for entries of *folder*.

    A folder's last change is that of anything below it. An entry nobody
    committed yet is not in the answer, nor is any in a project without history.
    """
    names = set(names)
    if not names or not has_history(root):
        return {}
    folder = folder.strip("/")
    prefix = f"{folder}/" if folder else ""
    until = time.monotonic() + _SECONDS
    found: dict[str, dict] = {}
    recent = _log(root, until, "--name-only", f"-n{_COMMITS}", "--", folder or ".")
    for commit in recent.split(_START)[1:]:
        head, *paths = commit.splitlines()
        for path in paths:
            if path.startswith(prefix):
                name = path[len(prefix) :].split("/", 1)[0]
                if name in names and name not in found:
                    found[name] = _described(head)
        if len(found) == len(names):
            return found
    for name in sorted(names - found.keys()):
        one = _log(root, until, "-n1", "--", f"{prefix}{name}")
        if one:
            found[name] = _described(one[1:].splitlines()[0])
    return found


def _log(root, until: float, *arguments: str) -> str:
    left = until - time.monotonic()
    if left <= 0:
        return ""
    command = ["git", "-c", "core.quotePath=off", "--literal-pathspecs", "log", _FORMAT]
    try:
        run = project_git.run(
            [*command, *arguments],
            cwd=Path(root),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=left,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("no history of %s: %s", root, exc)
        return ""
    return run.stdout if run.returncode == 0 else ""


def _described(head: str) -> dict:
    author, at, commit, message = head.split(_PART, 3)
    when = datetime.fromtimestamp(int(at), tz=timezone.utc)
    return {
        "author": author,
        "time_ago": _("%(time)s ago") % {"time": timesince(when, depth=1)},
        "message": message[:80],
        "hash": commit,
    }
