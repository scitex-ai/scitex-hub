"""Durable audit record of one account deletion (who, when, what, outcome).

Deliberately NOT a foreign key to ``User``: the record must outlive the user
row it describes. It keeps the username and id so a failed deletion can be
retried after the request that started it is gone
(``manage.py purge_deleted_user``).
"""

from __future__ import annotations

from django.db import models


class AccountDeletion(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        FAILED = "failed", "Failed (retry with purge_deleted_user)"
        COMPLETED = "completed", "Completed"

    class Source(models.TextChoices):
        SELF = "self", "User request"
        ADMIN = "admin", "Django admin"
        OPERATOR = "operator", "Operator command"

    user_id = models.IntegerField(db_index=True)
    username = models.CharField(max_length=150, db_index=True)
    source = models.CharField(max_length=16, choices=Source.choices)
    requested_by_id = models.IntegerField(null=True, blank=True)
    requested_by_username = models.CharField(max_length=150, blank=True)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    #: {artifact: {"status": "ok"|"failed"|"absent", "detail": str, "at": iso}}
    steps = models.JSONField(default=dict, blank=True)
    #: What was found before removal: store tenant ids, credit account id,
    #: database rows by model. Retries read the tenant ids from here.
    snapshot = models.JSONField(default=dict, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Account deletion"

    def failed_steps(self) -> list[str]:
        return [k for k, v in self.steps.items() if v.get("status") == "failed"]

    def __str__(self):
        return f"deletion of {self.username} (#{self.user_id}): {self.status}"
