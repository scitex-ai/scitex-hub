#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2025-11-29 04:54:30 (ywatanabe)"

"""
Signals for Gitea repository creation and deletion.

Automatically creates Gitea repositories when Django projects are created.
Automatically deletes Gitea repositories when Django projects are deleted.
"""

import logging

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from ..models import Project
from ..services.repository_request import ask_for_repository
from .project_initialization import _clone_gitea_repo_to_data_dir

logger = logging.getLogger(__name__)


def record_repository(project, repo: dict) -> None:
    """Write down which repository of the Git server is the project's own."""
    project.gitea_repo_url = repo.get("html_url", "")
    project.gitea_clone_url = repo.get("clone_url", "")
    project.gitea_ssh_url = repo.get("ssh_url", "")
    project.gitea_repo_id = repo.get("id")
    project.gitea_repo_name = repo.get("name", project.slug)
    project.git_url = repo.get("clone_url", "")  # HTTPS URL for cloning
    project.gitea_enabled = True
    project.save(
        update_fields=[
            "gitea_repo_url",
            "gitea_clone_url",
            "gitea_ssh_url",
            "gitea_repo_id",
            "gitea_repo_name",
            "git_url",
            "gitea_enabled",
        ]
    )


def make_repository(project, client) -> None:
    """A new repository of the project's name, under its owner's."""
    is_private = project.visibility == "private"
    logger.info(
        f"Creating Gitea repository: {project.owner.username}/{project.slug} (private={is_private})"
    )
    repo = ask_for_repository(
        project,
        client,
        name=project.slug,
        description=project.description or f"SciTeX project: {project.name}",
        private=is_private,
        auto_init=True,  # Initialize with README
        gitignores="Python",  # Add Python .gitignore
        license="MIT",  # Default license
        readme="Default",
        owner=project.owner.username,  # Create under specific user
    )
    record_repository(project, repo)


@receiver(post_save, sender=Project)
def create_gitea_repository(sender, instance, created, **kwargs):
    """
    Automatically create Gitea repository when a new Project is created.

    Args:
        sender: The model class (Project)
        instance: The Project instance
        created: Boolean indicating if this is a new instance
        **kwargs: Additional keyword arguments
    """
    # Only create repo for new projects, and none for a project that comes with
    # one (a restored repository).
    if not created or instance.gitea_repo_id:
        return

    # Gitea integration is always enabled (core feature)
    try:
        import requests.exceptions

        from apps.infra.gitea_app.api_client import GiteaAPIError, GiteaClient

        # Initialize Gitea client
        try:
            client = GiteaClient()
        except (
            requests.exceptions.ConnectionError,
            ConnectionRefusedError,
        ) as e:
            logger.warning(
                f"Gitea unavailable during project creation for {instance.slug}: {e}"
            )
            logger.info(
                "Project created WITHOUT a Gitea repository, and NOTHING WILL RETRY: "
                "there is no reconciler, no queued task and no backfill command, so "
                "it stays repo-less until a human creates it. Find affected rows with "
                "Project.objects.filter(gitea_repo_id__isnull=True)."
            )
            return

        # Prepare repository data
        repo_name = instance.slug

        # Check if repository already exists
        try:
            client.get_repository(owner=instance.owner.username, repo=repo_name)

            # Not ours: it was here before the project. Taking over its address made
            # two projects act on one repository (three pairs, 2026-12-25).
            logger.warning(
                f"{instance.owner.username}/{repo_name} exists already; the new "
                "project has no repository"
            )
            return

        except (
            requests.exceptions.ConnectionError,
            ConnectionRefusedError,
        ) as e:
            logger.warning(
                f"Gitea unavailable when checking existing repo for {repo_name}: {e}"
            )
            return
        except GiteaAPIError as e:
            if e.status_code != 404:
                # Slow or away: whether the name is free is not known.
                logger.warning(f"No repository asked for {repo_name}: {e}")
                return
            # Repository doesn't exist, create it

        # Ensure Gitea user exists before creating repository
        from apps.infra.gitea_app.exceptions import (
            GiteaConnectionError,
            GiteaUserCreationError,
        )
        from apps.infra.gitea_app.services.gitea_sync_service import (
            ensure_gitea_user_exists,
        )

        try:
            ensure_gitea_user_exists(instance.owner)
        except GiteaConnectionError as e:
            logger.warning(f"Gitea unavailable when creating user: {e}")
            logger.info(
                "Project created WITHOUT a Gitea repository, and NOTHING WILL RETRY: "
                "there is no reconciler, no queued task and no backfill command, so "
                "it stays repo-less until a human creates it. Find affected rows with "
                "Project.objects.filter(gitea_repo_id__isnull=True)."
            )
            return
        except GiteaUserCreationError as e:
            logger.error(f"Failed to create Gitea user {instance.owner.username}: {e}")
            logger.error("Cannot create repository without Gitea user account")
            return

        make_repository(instance, client)
        logger.info(f"✓ Gitea repository created: {instance.gitea_repo_url}")

        # Clone repository to Django data directory
        _clone_gitea_repo_to_data_dir(instance)

    except (requests.exceptions.ConnectionError, ConnectionRefusedError):
        # Gitea unavailable - log warning but don't fail project creation
        logger.warning(f"Gitea unavailable for {instance.slug}: Connection refused")
        logger.info(
            "Project created WITHOUT a Gitea repository, and NOTHING WILL RETRY: "
            "there is no reconciler, no queued task and no backfill command, so "
            "it stays repo-less until a human creates it. Find affected rows with "
            "Project.objects.filter(gitea_repo_id__isnull=True)."
        )
    except Exception as e:
        # Project creation deliberately survives a Gitea failure, but the project
        # is then INCOMPLETE and this line is the only place that says so.
        # Recording the reason on the ROW is the real fix — see card
        # hub-project-created-without-gitea-repo-is-silent-and-never-reconciled-20260811
        logger.error(
            f"Failed to create Gitea repository for {instance.slug}: {e}. "
            f"The project row was SAVED and has no repository; nothing retries this. "
            f"Find affected rows with Project.objects.filter(gitea_repo_id__isnull=True)."
        )
        logger.exception("Full traceback:")


@receiver(post_delete, sender=Project)
def delete_gitea_repository(sender, instance, **kwargs):
    """
    Automatically delete Gitea repository when a Django Project is deleted.

    Ensures that deleting a project from SciTeX Hub also removes the
    corresponding repository from Gitea to maintain consistency.

    Args:
        sender: The model class (Project)
        instance: The Project instance being deleted
        **kwargs: Additional keyword arguments
    """
    # Skip if no Gitea repo associated
    if not instance.gitea_repo_url or not instance.gitea_repo_id:
        logger.info(
            f"No Gitea repository associated with project {instance.slug}, skipping deletion"
        )
        return

    try:
        import requests.exceptions

        from apps.infra.gitea_app.api_client import GiteaAPIError, GiteaClient

        logger.info(f"Deleting Gitea repository for project {instance.slug}")

        # Initialize Gitea client
        try:
            client = GiteaClient()
        except (
            requests.exceptions.ConnectionError,
            ConnectionRefusedError,
        ) as e:
            logger.warning(
                f"Gitea unavailable during project deletion for {instance.slug}: {e}"
            )
            logger.warning(
                "Gitea repository was NOT deleted. Please manually delete it or use cleanup command."
            )
            return

        # Delete repository in Gitea
        try:
            client.delete_repository(
                owner=instance.owner.username,
                repo=instance.gitea_repo_name or instance.slug,
                expected_id=instance.gitea_repo_id,
            )
            logger.info(
                f"✓ Gitea repository deleted: {instance.owner.username}/{instance.slug}"
            )
        except GiteaAPIError as e:
            logger.warning(
                f"Gitea repository may not exist or was already deleted: {instance.owner.username}/{instance.slug}"
            )
            logger.debug(f"Error details: {e}")

    except (requests.exceptions.ConnectionError, ConnectionRefusedError):
        logger.warning(f"Gitea unavailable for {instance.slug}: Connection refused")
        logger.warning(
            "Gitea repository was NOT deleted. Please manually delete it or use cleanup command."
        )
    except Exception as e:
        logger.error(f"Failed to delete Gitea repository for {instance.slug}: {e}")
        logger.exception("Full traceback:")


# EOF
