#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Signal receivers for auth_app models.

Moved out of models.py (which only defines tables). Connected by
``AuthAppConfig.ready()``, which imports this module once.
"""

import logging

from allauth.mfa.webauthn.internal.flows import did_use_passwordless_login
from django.contrib.auth.models import User
from django.contrib.auth.signals import user_logged_in
from django.db.models.signals import post_save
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


# Gitea / workspace / store cleanup on user deletion is NOT a signal any more:
# the old pre_delete receiver called DELETE /admin/users/<name> without purge,
# which Gitea refuses for a user who owns repositories, and only logged a
# warning -- so every deleted user with a project kept their Gitea account
# (UX audit M11). Deletion goes through
# apps.infra.accounts_app.services.account_deletion.delete_user_account, which
# records each artifact's outcome and fails loud.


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
            elif did_use_passwordless_login(request, user):
                method = "passkey"

        LoginHistory.log_login(user, request, method=method)

        # Also update UserProfile login tracking
        if hasattr(user, "auth_profile"):
            user.auth_profile.last_login_at = timezone.now()
            user.auth_profile.total_login_count += 1
            user.auth_profile.save(update_fields=["last_login_at", "total_login_count"])

        logger.info(f"Login recorded: {user.username} via {method}")
    except Exception as e:
        logger.error(f"Failed to log login for {user.username}: {e}")
