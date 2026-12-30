# -*- coding: utf-8 -*-
# Timestamp: "2025-11-14 17:45:00 (ywatanabe)"
# File: ./apps/workspace_app/models.py

"""
Workspace models for tracking user container state
"""

from django.conf import settings
from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class UserWorkspace(models.Model):
    """Track user workspace container state"""

    user = models.OneToOneField(
        User, on_delete=models.CASCADE, related_name="workspace"
    )

    # Container info
    container_id = models.CharField(max_length=64, blank=True, null=True)
    container_name = models.CharField(max_length=255, blank=True, null=True)

    # State tracking
    is_running = models.BooleanField(default=False)
    last_started_at = models.DateTimeField(null=True, blank=True)
    last_stopped_at = models.DateTimeField(null=True, blank=True)
    last_activity_at = models.DateTimeField(null=True, blank=True)

    # Resource usage (for monitoring)
    cpu_limit = models.IntegerField(default=200000)  # CPU quota (2 cores = 200000)
    memory_limit = models.BigIntegerField(default=8589934592)  # 8GB in bytes

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "workspace_user_workspace"
        verbose_name = "User Workspace"
        verbose_name_plural = "User Workspaces"
        ordering = ["-last_activity_at"]

    def __str__(self):
        status = "running" if self.is_running else "stopped"
        return f"{self.user.username}'s workspace ({status})"

    def mark_activity(self):
        """Mark workspace as active"""
        self.last_activity_at = timezone.now()
        self.save(update_fields=["last_activity_at"])

    def mark_started(self):
        """Mark workspace as started"""
        self.is_running = True
        self.last_started_at = timezone.now()
        self.last_activity_at = timezone.now()
        self.save(update_fields=["is_running", "last_started_at", "last_activity_at"])

    def mark_stopped(self):
        """Mark workspace as stopped"""
        self.is_running = False
        self.last_stopped_at = timezone.now()
        self.save(update_fields=["is_running", "last_stopped_at"])


class WorkspaceFeedback(models.Model):
    """A private problem report or suggestion from a signed-in user."""

    class Kind(models.TextChoices):
        PROBLEM = "problem", _("Problem")
        SUGGESTION = "suggestion", _("Suggestion")

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="workspace_feedback",
    )
    kind = models.CharField(max_length=10, choices=Kind.choices)
    message = models.TextField(max_length=4000)
    # db_default: code that does not know this column (the previous release,
    # e.g. after a rollback) can still save feedback.
    recent_activity = models.JSONField(default=list, db_default=[], blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


# EOF
