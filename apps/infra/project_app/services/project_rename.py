"""Rename a project for real: its URL, its Gitea repository and its directory.

Before this, the Settings page changed only the display name; the slug (the
``/<owner>/<slug>/`` URL), the Gitea repository and the project directory kept
the old name (operator, 2026-12-17: rename ``seri-survey-demo`` to
``seri-demo``). A rename now moves all of them, or none:

1. the project directory ``.../proj/<old>`` -> ``.../proj/<new>``;
2. the Gitea repository (``PATCH /repos/{owner}/{old}`` with the new name);
3. the database row (``name``, ``slug``, Gitea fields) plus a
   :class:`ProjectSlugHistory` row, so the old URL keeps working
   (``middleware_slug_redirect``).

Each step that fails undoes the steps before it, in reverse order, and the
rename raises :class:`RenameRefused` / :class:`RenameFailed`. After the three
succeed, the local clone's ``origin`` URL is pointed at the renamed
repository (best effort: Gitea also redirects the old repository URL).

Owner, or staff who can edit the project.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from django.db import transaction

logger = logging.getLogger(__name__)


class RenameRefused(Exception):
    """The rename was not attempted: ``code`` says why (``status`` for HTTP)."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


class RenameFailed(Exception):
    """A step failed; everything done before it was undone."""


@dataclass
class RenamePlan:
    old_slug: str
    new_slug: str
    new_name: str
    old_dir: Path | None
    new_dir: Path | None


def may_rename(user, project) -> bool:
    if not getattr(user, "is_authenticated", False) or project is None:
        return False
    if getattr(project, "project_type", "local") != "local":
        return False
    return (project.owner_id == user.pk or user.is_staff) and project.can_edit(user)


def slug_for(name: str) -> str:
    """The URL name a project called ``name`` gets (creation's own rule)."""
    from apps.infra.project_app.models import Project

    return Project.generate_unique_slug(name)


def _base_dir(project) -> Path:
    from apps.infra.project_app.services.project_filesystem import (
        get_project_filesystem_manager,
    )

    manager = get_project_filesystem_manager(project.owner)
    return Path(manager._get_effective_base_path(project))


def plan_rename(project, new_name: str) -> RenamePlan:
    """Check ``new_name``; the plan, or :class:`RenameRefused`."""
    from apps.infra.project_app.models import Project

    new_name = (new_name or "").strip()
    valid, error = Project.validate_repository_name(new_name)
    if not valid:
        raise RenameRefused("invalid_name", error)
    if project.is_home:
        raise RenameRefused(
            "project_protected", "the home project cannot be renamed", 422
        )
    new_slug = slug_for(new_name)
    others = Project.objects.filter(owner=project.owner).exclude(pk=project.pk)
    if others.filter(slug=new_slug).exists() or others.filter(name=new_name).exists():
        raise RenameRefused(
            "project_exists", f'you already have a project named "{new_name}"', 409
        )
    base = _base_dir(project)
    old_dir = base / project.slug
    new_dir = base / new_slug
    if new_slug != project.slug and os.path.lexists(new_dir):
        raise RenameRefused(
            "project_exists", f'a directory "{new_slug}" already exists', 409
        )
    return RenamePlan(
        old_slug=project.slug,
        new_slug=new_slug,
        new_name=new_name,
        old_dir=old_dir if old_dir.is_dir() else None,
        new_dir=new_dir,
    )


# --------------------------------------------------------------------------
# steps (each with its undo)
# --------------------------------------------------------------------------


def _gitea_client():
    from apps.infra.gitea_app.api_client import GiteaClient

    return GiteaClient()


def _has_gitea_repo(project) -> bool:
    return bool(
        project.gitea_repo_id or project.gitea_enabled or project.gitea_repo_name
    )


def _rename_gitea(project, old: str, new: str) -> dict:
    """Rename the repository; the repository Gitea answers with."""
    client = _gitea_client()
    return (
        client.update_repository(owner=project.owner.username, repo=old, name=new) or {}
    )


def _save_row(project, plan: RenamePlan, user, repo: dict) -> None:
    from apps.infra.project_app.models import ProjectSlugHistory

    with transaction.atomic():
        fields = ["name", "slug", "updated_at"]
        project.name = plan.new_name
        project.slug = plan.new_slug
        if repo:
            project.gitea_repo_name = repo.get("name", plan.new_slug)
            project.gitea_repo_url = repo.get("html_url", project.gitea_repo_url)
            project.gitea_clone_url = repo.get("clone_url", project.gitea_clone_url)
            project.gitea_ssh_url = repo.get("ssh_url", project.gitea_ssh_url)
            fields += [
                "gitea_repo_name",
                "gitea_repo_url",
                "gitea_clone_url",
                "gitea_ssh_url",
            ]
        if project.git_clone_path and plan.old_dir is not None:
            if Path(project.git_clone_path) == plan.old_dir:
                project.git_clone_path = str(plan.new_dir)
                fields.append("git_clone_path")
        project.save(update_fields=fields)
        # The new name may be one this project (or its owner) used before.
        ProjectSlugHistory.objects.filter(
            owner=project.owner, old_slug=plan.new_slug
        ).delete()
        # The old name now leads here, even if it once led to another project.
        ProjectSlugHistory.objects.update_or_create(
            owner=project.owner,
            old_slug=plan.old_slug,
            defaults={"project": project, "renamed_by": user},
        )


def _point_origin(plan: RenamePlan) -> None:
    """Best effort: the local clone's ``origin`` names the renamed repository."""
    if plan.new_dir is None or not (plan.new_dir / ".git").exists():
        return
    from apps.infra.project_app.views.repository.api.git_utils import run_git_command

    ok, url, _err = run_git_command(plan.new_dir, ["remote", "get-url", "origin"])
    old_tail = f"/{plan.old_slug}.git"
    if ok and url.strip().endswith(old_tail):
        new_url = url.strip()[: -len(old_tail)] + f"/{plan.new_slug}.git"
        run_git_command(plan.new_dir, ["remote", "set-url", "origin", new_url])


# --------------------------------------------------------------------------
# the rename
# --------------------------------------------------------------------------


def rename_project(project, new_name: str, user) -> dict:
    """Rename ``project`` to ``new_name`` (the caller checked :func:`may_rename`)."""
    plan = plan_rename(project, new_name)
    if plan.new_slug == plan.old_slug:
        # Only the display name changes (e.g. letter case): nothing moves.
        project.name = plan.new_name
        project.save(update_fields=["name", "updated_at"])
        return _answer(project, plan)

    undo = []
    try:
        if plan.old_dir is not None:
            os.rename(plan.old_dir, plan.new_dir)
            undo.append(lambda: os.rename(plan.new_dir, plan.old_dir))
        repo = {}
        if _has_gitea_repo(project):
            repo = _rename_gitea(project, plan.old_slug, plan.new_slug)
            undo.append(lambda: _rename_gitea(project, plan.new_slug, plan.old_slug))
        _save_row(project, plan, user, repo)
    except Exception as exc:
        for step in reversed(undo):
            try:
                step()
            except Exception:  # noqa: BLE001 - keep undoing; log what is left
                logger.exception(
                    "rename of project %s: an undo step failed", project.pk
                )
        project.refresh_from_db()
        logger.warning(
            "rename of project %s failed and was undone: %r", project.pk, exc
        )
        raise RenameFailed(f"the rename failed and was undone: {exc}") from exc

    _point_origin(plan)
    logger.info("project %s renamed %s -> %s", project.pk, plan.old_slug, plan.new_slug)
    return _answer(project, plan)


def _answer(project, plan: RenamePlan) -> dict:
    handle = f"{project.owner.username}/{project.slug}"
    return {
        "old_slug": plan.old_slug,
        "slug": project.slug,
        "name": project.name,
        "handle": handle,
        "web_url": f"/{handle}/",
    }
