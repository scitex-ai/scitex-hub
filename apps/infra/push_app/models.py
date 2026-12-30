"""A user's devices that receive notifications, and what was announced."""

import hashlib
import uuid

from django.conf import settings
from django.db import models


class PushSubscription(models.Model):
    """One browser or Home Screen app that agreed to notifications.

    The endpoint is the address the push service gave that browser. It belongs
    to the device, not to the account: when another account subscribes on the
    same device, the row moves to that account.
    """

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="push_subscriptions",
    )
    endpoint = models.TextField(unique=True)
    p256dh = models.CharField(max_length=100)
    auth = models.CharField(max_length=40)
    label = models.CharField(max_length=80, blank=True)
    #: The language the page had when the device was added; notifications use it.
    language = models.CharField(max_length=10, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_success_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "pk"]

    def __str__(self):
        return f"{self.label or 'device'} ({self.public_id})"

    @property
    def fingerprint(self) -> str:
        """Lets a page recognise its own device without showing the endpoint."""
        return hashlib.sha256(self.endpoint.encode()).hexdigest()


class PushAnnouncement(models.Model):
    """What a user was already told, so that it is told once.

    ``key`` stays on the server; it is never part of a notification.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+"
    )
    key = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "key"], name="push_told_once")
        ]

    def __str__(self):
        return self.key
