"""Ask the Git server for a project's repository, also when it is slow to answer.

A request the Hub gave up on can still be carried out. The repository then
belonged to no project and blocked the name, or it was taken for one that had
been there before. The other way round was worse: a repository that had been
there before was taken for this one and deleted with the failed project.

So a repository counts as the one this attempt asked for only when the server
had said "there is none of this name" (404, nothing else), the request's outcome
is unknown, and the repository was made after the request and holds no more than
the first commit.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

from apps.infra.gitea_app.api_client import GiteaAPIError

from ..models import Project

logger = logging.getLogger(__name__)

#: The server makes the first commit within this request; on a busy disk that
#: took more than the client's usual 10 s (2026-12-25).
CREATE_SECONDS = 30
#: How often, and how many seconds apart, to look for it after that.
LOOKS, PAUSE = 4, 3
#: The server gives whole seconds.
_ROUNDING = timedelta(seconds=1)


def ask_for_repository(project: Project, client, pause=PAUSE, **wanted) -> Dict:
    """The new repository. Only after the server said that none has this name.

    Raises GiteaAPIError when there is none in the end.
    """
    project._repository_asked_at = datetime.now(timezone.utc)
    try:
        repo = client.create_repository(timeout=CREATE_SECONDS, **wanted)
    except GiteaAPIError as error:
        if error.status_code is not None and error.status_code < 500:
            project._repository_asked_at = None  # a clear no: none was made
            raise
        repo = arrived(project, client, pause=pause)
        if repo is None:
            raise
        logger.warning(
            "The Git server was slow; %s/%s is there now",
            project.owner.username,
            project.slug,
        )
    project._repository_asked_at = None
    return repo


def arrived(project: Project, client, looks=LOOKS, pause=PAUSE) -> Optional[Dict]:
    """The repository this attempt asked for, if it has been made by now."""
    asked = getattr(project, "_repository_asked_at", None)
    if asked is None:
        return None
    for look in range(looks):
        if look:
            time.sleep(pause)
        try:
            repo = client.get_repository(project.owner.username, project.slug)
            if not _is_from(repo, asked):
                return None
            return None if client.has_work(project.owner.username, repo) else repo
        except GiteaAPIError:
            continue  # not yet, or no answer yet
    return None


def _is_from(repo: Dict, asked: datetime) -> bool:
    """Made after the request, and no project's. In doubt: no."""
    try:
        made = datetime.fromisoformat(str(repo["created_at"]).replace("Z", "+00:00"))
        if made < asked - _ROUNDING:
            return False
    except (KeyError, ValueError, TypeError):
        return False
    return not Project.objects.filter(gitea_repo_id=repo.get("id")).exists()


def remove_unclaimed(project: Project, client) -> None:
    """Delete what a failed creation asked for and no project got."""
    repo = arrived(project, client, looks=2)
    if repo is None:
        return
    name = f"{project.owner.username}/{project.slug}"
    client.delete_repository(
        project.owner.username, project.slug, expected_id=repo["id"]
    )
    logger.warning("Removed late repository %s", name)


# EOF
