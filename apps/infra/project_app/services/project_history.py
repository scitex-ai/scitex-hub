"""Whether a project has a Git history of its own, and where it can be cloned.

Git looks for a repository in the folders above, too. A project without one (the
public example is only files) stands inside the Hub's own checkout, so a Git
command there answers about the Hub. Ask :func:`has_history` first.
"""

from __future__ import annotations

from pathlib import Path


def has_history(root) -> bool:
    """Whether *root*, a project's folder, is a Git repository itself."""
    return bool(root) and (Path(root) / ".git").exists()


def clone_addresses(project) -> dict | None:
    """``{"https": ..., "ssh": ...}`` of the project's repository, or ``None``."""
    from django.conf import settings

    if getattr(project, "project_type", "local") == "remote" or not (
        project.gitea_repo_id or project.gitea_enabled or project.gitea_repo_name
    ):
        return None
    path = f"{project.owner.username}/{project.slug}.git"
    web = getattr(settings, "SCITEX_HUB_GITEA_URL", "http://127.0.0.1:3000")
    domain = getattr(settings, "SCITEX_HUB_GIT_DOMAIN", "127.0.0.1")
    port = getattr(settings, "SCITEX_HUB_GITEA_SSH_PORT", "2222")
    return {"https": f"{web}/{path}", "ssh": f"ssh://git@{domain}:{port}/{path}"}


# EOF
