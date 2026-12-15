"""The account-link table and the audit log of every link, unlink and switch.

Registered under the ``auth_app`` label (imported from ``auth_app/models.py``),
like ``account_linking.models``.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q


class AccountLink(models.Model):
    """Two accounts one person proved they hold, by signing in to both.

    Stored once per pair, smaller user id first, so a pair can never be
    linked twice in opposite directions. Each side's session-auth hash is
    kept from the moment of linking: when either password changes, the hash
    no longer matches and the link stops working (service.valid_link).
    """

    low = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+"
    )
    high = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+"
    )
    low_auth_hash = models.CharField(max_length=128)
    high_auth_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["low", "high"], name="auth_app_account_link_pair_unique"
            ),
            models.CheckConstraint(
                condition=Q(low__lt=F("high")),
                name="auth_app_account_link_pair_ordered",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.low_id} <-> {self.high_id}"


class AccountSwitchEvent(models.Model):
    """One audit row per link, unlink, switch, or refused attempt."""

    class Action(models.TextChoices):
        LINK = "link", "Linked"
        UNLINK = "unlink", "Unlinked"
        SWITCH = "switch", "Switched"
        REFUSED = "refused", "Refused"

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    target = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    # Usernames survive the accounts' deletion, so the trail stays readable.
    actor_username = models.CharField(max_length=150)
    target_username = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=16, choices=Action.choices)
    reason = models.CharField(max_length=100, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["actor", "-created_at"])]

    def __str__(self) -> str:
        return f"{self.action} {self.actor_username} -> {self.target_username}"
