#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Repository Health Check Service

Monitors and manages the health of Django projects and their corresponding
Gitea repositories. Ensures strict 1:1 mapping between:
  Local filesystem ↔ Django Project ↔ Gitea Repository
"""

import logging
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from django.contrib.auth.models import User
from django.db.models import Q
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.infra.gitea_app.api_client import GiteaAPIError, GiteaClient
from apps.infra.project_app.models import Project
from apps.infra.project_app.services.failed_answer import told
from apps.infra.project_app.services.project_creation import user_project_path

logger = logging.getLogger(__name__)

AWAY = gettext_lazy("The Git server cannot be reached now; nothing was changed.")


class GitServerAway(Exception):
    """The Git server did not answer, so nothing is known about a repository."""


class RepositoryHealthIssue:
    """Represents a single repository health issue"""

    ISSUE_TYPES = {
        "orphaned_in_gitea": "Orphaned in Gitea",
        "missing_in_gitea": "Missing in Gitea",
        "missing_directory": "Missing local directory",
        "healthy": "Healthy",
    }

    def __init__(
        self,
        issue_type: str,
        project_slug: str = None,
        gitea_name: str = None,
        message: str = None,
        detail: str = None,
    ):
        self.issue_type = issue_type
        # Language-neutral part of the message (e.g. a path), so the client can
        # render a translated sentence around it.
        self.detail = detail
        self.project_slug = project_slug or gitea_name
        self.gitea_name = gitea_name
        self.message = message or self.ISSUE_TYPES.get(issue_type, "Unknown issue")
        self.is_healthy = issue_type == "healthy"
        self.is_critical = issue_type in ["orphaned_in_gitea", "missing_in_gitea"]

    def to_dict(self):
        return {
            "issue_type": self.issue_type,
            "project_slug": self.project_slug,
            "gitea_name": self.gitea_name,
            "message": self.message,
            "detail": self.detail,
            "is_healthy": self.is_healthy,
            "is_critical": self.is_critical,
        }


class RepositoryHealthChecker:
    """Checks and monitors repository health for a user"""

    def __init__(self, user: User, client=None):
        self.user = user
        self.client = client or GiteaClient()

    def check_all_repositories(self) -> Tuple[List[RepositoryHealthIssue], Dict]:
        """
        Check health of all repositories for a user.

        Returns:
            Tuple of (issues_list, stats_dict)
        """
        issues = []
        stats = {
            "total_django_projects": 0,
            "total_gitea_repos": 0,
            "healthy_count": 0,
            "critical_issues": 0,
            "warnings": 0,
        }

        try:
            # Get all Django projects for this user
            django_projects = Project.objects.filter(owner=self.user)
            django_slugs = set(django_projects.values_list("slug", flat=True))
            stats["total_django_projects"] = len(django_slugs)

            # Get all Gitea repositories for this user
            try:
                gitea_repos = self.client.list_repositories(self.user.username)
                gitea_names = {repo["name"]: repo for repo in gitea_repos}
                stats["total_gitea_repos"] = len(gitea_names)
            except (GiteaAPIError, Exception) as e:
                logger.warning(
                    f"Could not fetch Gitea repos for {self.user.username}: {e}"
                )
                # Without an answer no repository is missing, and none is unused.
                raise GitServerAway from e

            # Check each Django project
            for project in django_projects:
                issue = self._check_django_project(project, gitea_names)
                issues.append(issue)
                if issue.is_healthy:
                    stats["healthy_count"] += 1
                elif issue.is_critical:
                    stats["critical_issues"] += 1
                else:
                    stats["warnings"] += 1

            # Check for orphaned Gitea repos
            for gitea_name in gitea_names.keys():
                if self._project_using(gitea_name) is None:
                    issue = RepositoryHealthIssue(
                        "orphaned_in_gitea",
                        gitea_name=gitea_name,
                        message="Repository exists in Gitea but no Django project found",
                    )
                    issues.append(issue)
                    stats["critical_issues"] += 1

        except Exception as e:
            logger.error(f"Error checking repository health: {e}")
            raise

        return issues, stats

    def _check_django_project(
        self, project: Project, gitea_names: Dict
    ) -> RepositoryHealthIssue:
        """Check health of a single Django project"""

        # Check if Gitea repo exists
        if (project.gitea_repo_name or project.slug) not in gitea_names:
            return RepositoryHealthIssue(
                "missing_in_gitea",
                project_slug=project.slug,
                message="Django project exists but Gitea repository not found",
            )

        # Check if local directory exists
        if project.git_clone_path:
            git_dir = Path(project.git_clone_path)
            if not git_dir.exists():
                return RepositoryHealthIssue(
                    "missing_directory",
                    project_slug=project.slug,
                    message="Local git directory missing",
                )

        # All checks passed
        return RepositoryHealthIssue(
            "healthy",
            project_slug=project.slug,
            message="Repository healthy and in sync",
        )

    def delete_orphaned_repository(self, gitea_name: str) -> Tuple[bool, str]:
        """
        Delete an orphaned Gitea repository.

        Returns:
            Tuple of (success: bool, message: str)
        """
        using = self._project_using(gitea_name)
        if using is not None:
            return False, _(
                'The project "%(name)s" uses this repository; it was not deleted.'
            ) % {"name": using.name}
        try:
            self.client.delete_repository(self.user.username, gitea_name)
            message = f"✓ Deleted Gitea repository: {self.user.username}/{gitea_name}"
            logger.info(message)
            return True, message
        except Exception as e:
            logger.exception(
                f"Failed to delete orphaned repo {self.user.username}/{gitea_name}"
            )
            return False, told(e)

    def sync_repository(self, project_slug: str) -> Tuple[bool, str]:
        """
        Sync a project's local directory with Gitea.

        Returns:
            Tuple of (success: bool, message: str)
        """
        try:
            project = Project.objects.get(owner=self.user, slug=project_slug)

            # Check if Gitea repo exists
            try:
                found = self._repository(project.gitea_repo_name or project_slug)
            except GitServerAway:
                return False, str(AWAY)
            if found is None:
                # Repo doesn't exist in Gitea - would need to recreate it
                return (
                    False,
                    f"Gitea repository doesn't exist for {project_slug}. Manual intervention needed.",
                )

            # Re-clone from Gitea if directory is missing
            if not project.git_clone_path or not Path(project.git_clone_path).exists():
                from apps.infra.project_app.signals.project_initialization import (
                    _clone_gitea_repo_to_data_dir,
                )

                if not _clone_gitea_repo_to_data_dir(project, scaffold=False):
                    return False, str(AWAY)
                return True, f"✓ Re-cloned repository {project_slug}"

            return True, f"✓ Repository {project_slug} is in sync"

        except Project.DoesNotExist:
            return False, f"Project {project_slug} not found"
        except Exception as e:
            logger.exception(f"Failed to sync repository {project_slug}")
            return False, told(e)

    def _repository(self, name: str) -> Optional[Dict]:
        """The person's repository of this name; None when the server has none."""
        try:
            return self.client.get_repository(self.user.username, name)
        except GiteaAPIError as e:
            if e.status_code == 404:
                return None
            raise GitServerAway from e

    def _project_using(self, name: str) -> Optional[Project]:
        """The project whose repository has this name. Gitea ignores its case."""
        return (
            Project.objects.filter(owner=self.user)
            .filter(
                Q(gitea_repo_name__iexact=name)
                | Q(gitea_repo_name="", slug__iexact=name)
                | Q(gitea_repo_name__isnull=True, slug__iexact=name)
            )
            .first()
        )

    def restore_orphaned_repository(
        self, gitea_name: str, project_name: str
    ) -> Tuple[bool, str, Optional[Project]]:
        """
        Make a project of a repository that no project uses.

        It is this repository, with its history, or none: under another name the
        repository itself is renamed. The project is created last, when its files
        are there. So a restore that fails leaves nothing behind, and nothing that
        would have to be deleted (deleting a project deletes its repository).

        Returns:
            Tuple of (success: bool, message: str, project or None)
        """
        from django.utils.text import slugify

        valid, error = Project.validate_repository_name(project_name)
        if not valid:
            return False, error, None
        slug = slugify(project_name)
        if Project.objects.filter(owner=self.user, slug=slug).exists():
            return False, _('A project "%(name)s" exists already.') % {"name": slug}, None
        folder = user_project_path(self.user, slug)
        if (folder / ".git").exists() or folder.is_symlink():
            return (
                False,
                _(
                    'A folder "%(name)s" with another history is there already. '
                    "Choose another name; nothing was changed."
                )
                % {"name": slug},
                None,
            )
        try:
            repo = self._repository(gitea_name)
            if repo is None:
                return (
                    False,
                    _('There is no repository "%(name)s" on the Git server.')
                    % {"name": gitea_name},
                    None,
                )
            if self._project_using(gitea_name) is not None:
                return False, _("A project uses this repository already."), None
            other = self._repository(slug)
            if other is not None and other.get("id") != repo.get("id"):
                return (
                    False,
                    _(
                        'Another repository is called "%(name)s" already. Choose '
                        "another name; nothing was changed."
                    )
                    % {"name": slug},
                    None,
                )
            old_name = repo.get("name", gitea_name)
            if old_name != slug:
                repo = self.client.update_repository(
                    self.user.username, old_name, name=slug
                )
        except GitServerAway:
            return False, str(AWAY), None
        except GiteaAPIError as e:
            logger.warning("Repository %s not renamed: %s", gitea_name, e)
            return False, str(AWAY), None

        project = Project(
            name=project_name,
            slug=slug,
            description=f"Restored from Gitea repository: {gitea_name}",
            owner=self.user,
            visibility="private",  # Default to private
            gitea_repo_url=repo.get("html_url", ""),
            gitea_clone_url=repo.get("clone_url", ""),
            gitea_ssh_url=repo.get("ssh_url", ""),
            gitea_repo_id=repo.get("id"),
            gitea_repo_name=repo.get("name", slug),
            gitea_enabled=True,
        )
        was_there = folder.exists()
        try:
            from apps.infra.project_app.signals.project_initialization import (
                _clone_gitea_repo_to_data_dir,
            )

            if not _clone_gitea_repo_to_data_dir(project, scaffold=False):
                raise GitServerAway
            # Nothing is to be added to what the person has.
            project._template_scaffold_pending = True
            project.save()
        except Exception:
            logger.exception("Repository %s was not restored", gitea_name)
            if not was_there and folder.is_dir():
                shutil.rmtree(folder, ignore_errors=True)  # only the fresh clone
            return False, self._named_back(old_name, slug), None
        logger.info("Restored project %s from repository %s", slug, gitea_name)
        return (
            True,
            _('The project "%(name)s" is restored, with its history.')
            % {"name": project_name},
            project,
        )

    def _named_back(self, old_name: str, slug: str) -> str:
        """Undo the new name of a repository; what to tell the person."""
        if old_name != slug:
            try:
                self.client.update_repository(self.user.username, slug, name=old_name)
            except GiteaAPIError:
                logger.exception("Repository %s keeps its new name %s", old_name, slug)
                return _(
                    "The Git server cannot be reached now, so the project was not "
                    'restored. The repository is called "%(name)s" now; nothing in it '
                    "was changed."
                ) % {"name": slug}
        return str(AWAY)


# EOF
