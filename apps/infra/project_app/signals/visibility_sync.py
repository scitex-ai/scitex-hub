#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2025-11-29 04:54:30 (ywatanabe)"

"""
Signals for synchronizing project visibility changes with Gitea.

Tracks visibility changes and syncs them to the Gitea repository.
"""

import logging

from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from ..models import Project

logger = logging.getLogger(__name__)


@receiver(pre_save, sender=Project)
def track_visibility_change(sender, instance, **kwargs):
    """
    Track old visibility value before saving.

    This signal handler records the previous visibility state so that
    post_save handlers can detect if the visibility has changed.
    """
    if instance.pk:
        try:
            old_instance = Project.objects.get(pk=instance.pk)
            instance._old_visibility = old_instance.visibility
        except Project.DoesNotExist:
            pass


@receiver(post_save, sender=Project)
def sync_project_visibility(sender, instance, created, **kwargs):
    """
    Sync project visibility changes with Gitea repository.

    When a Django project's visibility is changed (public ↔ private),
    update the corresponding Gitea repository.
    """
    # Only sync for existing projects
    if created:
        return

    # Skip if no Gitea repo associated. An address alone is not enough: it may be
    # that of another project's repository, and this can make it public.
    if not instance.gitea_repo_id:
        return

    # Check if visibility was changed
    if not hasattr(instance, "_old_visibility"):
        return

    if instance._old_visibility == instance.visibility:
        return

    try:
        from apps.infra.gitea_app.api_client import GiteaClient

        client = GiteaClient()
        is_private = instance.visibility == "private"

        name = instance.gitea_repo_name or instance.slug
        found = client.get_repository(instance.owner.username, name)
        if found.get("id") != instance.gitea_repo_id:
            logger.error(
                f"Visibility of {instance.slug} not synced: {name} is another repository"
            )
            return
        client.update_repository(instance.owner.username, name, private=is_private)

        logger.info(f"Synced visibility for {instance.slug}: {instance.visibility}")

    except Exception as e:
        logger.error(f"Failed to sync visibility for {instance.slug}: {e}")


# EOF
