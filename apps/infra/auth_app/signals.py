#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Signal receivers for auth_app models.

Moved out of models.py (which only defines tables). Connected by
``AuthAppConfig.ready()``, which imports this module once.
"""

import logging

from django.contrib.auth.models import User
from django.contrib.auth.signals import user_logged_in
from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver
from django.utils import timezone

from apps.infra.auth_app.models import LoginHistory, UserProfile

logger = logging.getLogger(__name__)


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    """Automatically create UserProfile when User is created"""
    if created:
        UserProfile.objects.create(user=instance)


@receiver(post_save, sender=User)
def save_user_profile(sender, instance, **kwargs):
    """Save UserProfile when User is saved"""
    if hasattr(instance, "auth_profile"):
        instance.auth_profile.save()


@receiver(pre_delete, sender=User)
def delete_gitea_user(sender, instance, **kwargs):
    """Delete corresponding Gitea user when Django user is deleted"""
    try:
        from apps.infra.gitea_app.api_client import GiteaAPIError, GiteaClient

        client = GiteaClient()
        client.delete_user(instance.username)
        logger.info(f"Deleted Gitea user: {instance.username}")
    except GiteaAPIError as e:
        logger.warning(f"Failed to delete Gitea user {instance.username}: {e}")
    except Exception as e:
        logger.error(f"Error deleting Gitea user {instance.username}: {e}")


@receiver(user_logged_in)
def log_user_login(sender, request, user, **kwargs):
    """Automatically log when a user logs in"""
    try:
        # Determine login method
        method = "email"  # Default
        if hasattr(request, "session"):
            # Check if this was a social login
            sociallogin = request.session.get("socialaccount_sociallogin")
            if sociallogin:
                provider = sociallogin.get("account", {}).get("provider", "")
                if provider in ["google", "github"]:
                    method = provider

        LoginHistory.log_login(user, request, method=method)

        # Also update UserProfile login tracking
        if hasattr(user, "auth_profile"):
            user.auth_profile.last_login_at = timezone.now()
            user.auth_profile.total_login_count += 1
            user.auth_profile.save(update_fields=["last_login_at", "total_login_count"])

        logger.info(f"Login recorded: {user.username} via {method}")
    except Exception as e:
        logger.error(f"Failed to log login for {user.username}: {e}")
