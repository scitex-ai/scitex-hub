"""Grouped errors, their sampled events and affected users.

Users are stored by id only (never email): ``ErrorEvent.user_id`` and
``ErrorGroupUser.user_id`` are plain integers, not foreign keys, so deleting
an account never deletes error history and the store holds no profile data.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models


class ErrorGroup(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        RESOLVED = "resolved", "Resolved"
        IGNORED = "ignored", "Ignored"

    fingerprint = models.CharField(max_length=64, unique=True)
    title = models.CharField(max_length=255)
    exc_type = models.CharField(max_length=255, blank=True, default="")
    logger_name = models.CharField(max_length=255, blank=True, default="")
    level = models.CharField(max_length=16, default="ERROR")
    source = models.CharField(max_length=32, default="django", db_index=True)
    culprit = models.CharField(max_length=255, blank=True, default="")

    count = models.BigIntegerField(default=0)
    user_count = models.IntegerField(default=0)
    first_seen = models.DateTimeField()
    last_seen = models.DateTimeField(db_index=True)
    first_release = models.CharField(max_length=128, blank=True, default="")
    last_release = models.CharField(max_length=128, blank=True, default="")

    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.OPEN, db_index=True
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    regressed_at = models.DateTimeField(null=True, blank=True)
    last_sample_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-last_seen"]
        indexes = [
            models.Index(fields=["status", "-last_seen"], name="errgrp_status_seen"),
            models.Index(fields=["-count"], name="errgrp_count"),
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.count})"


class ErrorEvent(models.Model):
    """A sampled occurrence (at most one per group per minute, last 50 kept)."""

    group = models.ForeignKey(
        ErrorGroup, on_delete=models.CASCADE, related_name="events"
    )
    timestamp = models.DateTimeField(db_index=True)
    level = models.CharField(max_length=16, default="ERROR")
    message = models.TextField(blank=True, default="")
    stacktrace = models.TextField(blank=True, default="")
    request_method = models.CharField(max_length=8, blank=True, default="")
    request_path = models.CharField(max_length=512, blank=True, default="")
    user_id = models.BigIntegerField(null=True, blank=True)
    app = models.CharField(max_length=64, blank=True, default="")
    release = models.CharField(max_length=128, blank=True, default="")
    hostname = models.CharField(max_length=128, blank=True, default="")
    process_role = models.CharField(max_length=32, blank=True, default="")
    extra = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-timestamp"]
        indexes = [models.Index(fields=["group", "-timestamp"], name="errevt_group_ts")]


class ErrorGroupUser(models.Model):
    """One row per (group, affected user id); the affected-users count."""

    group = models.ForeignKey(
        ErrorGroup, on_delete=models.CASCADE, related_name="users"
    )
    user_id = models.BigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["group", "user_id"], name="errgrpuser_unique"
            )
        ]
