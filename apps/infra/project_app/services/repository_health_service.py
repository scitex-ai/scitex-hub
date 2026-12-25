#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Repository Health Check Service

Monitors and manages the health of Django projects and their corresponding
Gitea repositories. Ensures strict 1:1 mapping between:
  Local filesystem ↔ Django Project ↔ Gitea Repository
"""

import logging
import os
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from django.contrib.auth.models import User
from django.db.models import F, Q
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.infra.gitea_app.api_client import GiteaAPIError, GiteaClient
from apps.infra.gitea_app.services.own_account import NotOwnAccount, login_of
from apps.infra.project_app.models import Project
from apps.infra.project_app.services.failed_answer import told
from apps.infra.project_app.services.project_creation import user_project_path
from apps.infra.project_app.services.project_git.bring import cannot_be_opened
from config.data_roots import orgs_data_root

logger = logging.getLogger(__name__)

AWAY = gettext_lazy("The Git server cannot be reached now; nothing was changed.")
NOT_YOURS = gettext_lazy(
    "The Git server has an account of your name that is not recorded as yours. "
    "Nothing was changed. Please contact us."
)


class GitServerAway(Exception):
    """The Git server did not answer, so nothing is known about a repository."""


class RepositoryHealthIssue:
    """Represents a single repository health issue"""

    ISSUE_TYPES = {
        "orphaned_in_gitea": "Orphaned in Gitea",
        "missing_in_gitea": "Missing in Gitea",
        "missing_directory": "Missing local directory",
        "history_not_opened": "History cannot be opened",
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
                gitea_repos = self.client.list_repositories(self._login())
                gitea_names = {repo["name"]: repo for repo in gitea_repos}
                stats["total_gitea_repos"] = len(gitea_names)
            except NotOwnAccount:
                gitea_names = {}  # no account of theirs, so no repositories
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
                known = gitea_names[gitea_name].get("id")
                if self._project_using(gitea_name, known) is None:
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
        names = {name.lower() for name in gitea_names}
        if (project.gitea_repo_name or project.slug).lower() not in names:
            return RepositoryHealthIssue(
                "missing_in_gitea",
                project_slug=project.slug,
                message="Django project exists but Gitea repository not found",
            )

        # Many projects are only files: their history never arrived.
        folder = self._folder(project)
        if not os.path.lexists(folder / ".git"):
            return RepositoryHealthIssue(
                "missing_directory",
                project_slug=project.slug,
                message="Local git directory missing",
            )
        if cannot_be_opened(folder):
            return RepositoryHealthIssue(
                "history_not_opened",
                project_slug=project.slug,
                message="The history in the project's folder cannot be opened",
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
        # The page may be older than a rename: ask what the name is now.
        try:
            repo = self._repository(gitea_name)
        except GitServerAway:
            return False, str(AWAY)
        if repo is None:
            return False, _(
                'There is no repository "%(name)s" on the Git server.'
            ) % {"name": gitea_name}
        using = self._project_using(gitea_name, repo.get("id"))
        if using is not None:
            return False, _(
                'The project "%(name)s" uses this repository; it was not deleted.'
            ) % {"name": using.name}
        try:
            self.client.delete_repository(
                self.user.username, gitea_name, expected_id=repo.get("id")
            )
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
        Give a project its history, and its repository when it has none.

        The files that are there stay as they are.

        Returns:
            Tuple of (success: bool, message: str)
        """
        from apps.infra.gitea_app.services.gitea_sync_service import (
            ensure_gitea_user_exists,
        )
        from apps.infra.project_app.signals.gitea_repository import (
            make_repository,
            record_repository,
        )
        from apps.infra.project_app.signals.project_initialization import (
            _clone_gitea_repo_to_data_dir,
        )

        try:
            project = Project.objects.get(owner=self.user, slug=project_slug)
            folder = self._folder(project)
            some_history = os.path.lexists(folder / ".git")
            has_history = some_history and not cannot_be_opened(folder)
            try:
                found = self._repository(project.gitea_repo_name or project_slug)
                if found is not None:
                    other = self._project_using(found["name"], found.get("id"))
                    if other is not None and other != project:
                        return False, _(
                            'The repository of this name belongs to the project "%(name)s"; '
                            "nothing was changed."
                        ) % {"name": other.name}
                    if has_history:
                        return True, f"✓ Repository {project_slug} is in sync"
                elif some_history:
                    return False, _(
                        "The history of this project is in its folder, but not on the "
                        "Git server. Nothing was changed."
                    )
                if folder != self._usual_folder(project):
                    return False, _(
                        "The files of this project are not in its usual folder. "
                        "Nothing was changed."
                    )
                if found is None:
                    # Its creation failed once, or it came from another account.
                    ensure_gitea_user_exists(self.user)
                    make_repository(project, self.client)
                elif project.gitea_repo_id != found.get("id"):
                    record_repository(project, found)
            except GitServerAway:
                return False, str(AWAY)
            except NotOwnAccount as e:
                logger.error("No Git account for project %s: %s", project.pk, e)
                return False, str(NOT_YOURS)
            except GiteaAPIError as e:
                logger.warning("No repository made for %s: %s", project_slug, e)
                return False, str(AWAY)

            if not _clone_gitea_repo_to_data_dir(project, scaffold=False):
                if found is None:
                    return False, _(
                        "The project has its own repository now, but its history could "
                        "not be fetched. Its files are as they were. Try Sync again."
                    )
                return False, str(AWAY)
            return True, _(
                'The project "%(name)s" has its history now; its files are as they were.'
            ) % {"name": project.name}

        except Project.DoesNotExist:
            return False, f"Project {project_slug} not found"
        except Exception as e:
            logger.exception(f"Failed to sync repository {project_slug}")
            return False, told(e)

    @staticmethod
    def _usual_folder(project: Project) -> Path:
        if project.org_owner_id:
            return orgs_data_root() / project.org_owner.slug / "proj" / project.slug
        return user_project_path(project.owner, project.slug)

    def _folder(self, project: Project) -> Path:
        """Where the project's files are: as recorded, else the usual place."""
        usual = self._usual_folder(project)
        recorded = Path(project.git_clone_path) if project.git_clone_path else usual
        if not recorded.exists():
            return usual
        if usual.exists() and recorded.samefile(usual):
            return usual
        return recorded

    def _login(self) -> str:
        """The person's own account. A name that is somebody else's shows nothing."""
        return login_of(self.user, self.client)

    def _repository(self, name: str) -> Optional[Dict]:
        """The person's repository of this name; None when the server has none."""
        try:
            return self.client.get_repository(self._login(), name)
        except NotOwnAccount:
            return None
        except GiteaAPIError as e:
            if e.status_code == 404:
                return None
            raise GitServerAway from e

    def _project_using(self, name: str, repo_id=None) -> Optional[Project]:
        """The project whose repository has this name or id. Gitea ignores capitals."""
        by_id = Q(gitea_repo_id=repo_id) if repo_id is not None else Q(pk__in=[])
        return (
            Project.objects.filter(owner=self.user)
            .filter(
                by_id
                | Q(gitea_repo_name__iexact=name)
                | Q(gitea_repo_name="", slug__iexact=name)
                | Q(gitea_repo_name__isnull=True, slug__iexact=name)
            )
            # The one with the id is its owner; a name can fit a second project.
            .order_by(F("gitea_repo_id").asc(nulls_last=True), "pk")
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
            if self._project_using(gitea_name, repo.get("id")) is not None:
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
