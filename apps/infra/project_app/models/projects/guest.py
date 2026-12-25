"""
Guest access models: GuestInvite, GuestAccessEvent.

A project owner lets an outside person use ONE project without a full account.
The person signs in with an ordinary, individually verified account (a "guest"
account when they had none); this module only records the invitation and the
audit trail. Access itself is an ordinary ``ProjectMembership`` with
``expires_at`` set, so every existing permission check applies unchanged.

The invite token is never stored: only its SHA-256 digest. The raw token is
shown to the owner once (link invite) or mailed once (email invite).
"""

import hashlib
import secrets

from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

#: Default length (days) the owner picks: how long the invite link stays
#: redeemable, and how long the guest's access lasts once accepted.
DEFAULT_ACCESS_DAYS = 30
#: Owner-adjustable bounds for the access length.
MIN_ACCESS_DAYS = 1
MAX_ACCESS_DAYS = 365


def hash_invite_token(raw: str) -> str:
    return hashlib.sha256((raw or "").encode()).hexdigest()


class GuestInvite(models.Model):
    """One single-use invitation for an outside person to one project."""

    ROLE_VIEWER = "viewer"
    ROLE_COMMENTER = "commenter"
    ROLE_EDITOR = "editor"
    ROLE_CHOICES = [
        (ROLE_VIEWER, _("Viewer")),
        (ROLE_COMMENTER, _("Commenter")),
        (ROLE_EDITOR, _("Editor")),
    ]
    #: Role of the invite -> role of the member, which gives the level.
    MEMBER_ROLE = {
        ROLE_VIEWER: "viewer",
        ROLE_COMMENTER: "commenter",
        ROLE_EDITOR: "collaborator",
    }

    STATUS_PENDING = "pending"
    STATUS_ACCEPTED = "accepted"
    STATUS_REVOKED = "revoked"
    STATUS_EXPIRED = "expired"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_ACCEPTED, "Active"),
        (STATUS_REVOKED, "Revoked"),
        (STATUS_EXPIRED, "Expired"),
    ]

    project = models.ForeignKey(
        "Project", on_delete=models.CASCADE, related_name="guest_invites"
    )
    invited_by = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="guest_invites_sent"
    )
    # Blank = a link invite (any one verified account may redeem it, once).
    email = models.EmailField(blank=True, default="")
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default=ROLE_VIEWER)
    access_days = models.PositiveSmallIntegerField(default=DEFAULT_ACCESS_DAYS)
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    status = models.CharField(
        max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    link_expires_at = models.DateTimeField()
    accepted_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="guest_invites_accepted",
    )
    accepted_at = models.DateTimeField(null=True, blank=True)
    access_expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="guest_invites_revoked",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["project", "status"])]

    def __str__(self):
        who = self.email or "link"
        return f"guest {who} -> {self.project_id} ({self.status})"

    @staticmethod
    def new_token() -> str:
        return secrets.token_urlsafe(32)

    @property
    def permission_level(self) -> str:
        from ..repository.project import ProjectMembership

        return ProjectMembership.LEVEL_OF_ROLE[self.membership_role]

    @property
    def membership_role(self) -> str:
        return self.MEMBER_ROLE[self.role]

    def link_is_expired(self, now=None) -> bool:
        return (now or timezone.now()) >= self.link_expires_at

    def is_redeemable(self, now=None) -> bool:
        return self.status == self.STATUS_PENDING and not self.link_is_expired(now)

    def display_status(self, now=None) -> str:
        """What the owner sees: pending/active/expired/revoked."""
        now = now or timezone.now()
        if self.status == self.STATUS_PENDING and self.link_is_expired(now):
            return self.STATUS_EXPIRED
        if (
            self.status == self.STATUS_ACCEPTED
            and self.access_expires_at
            and self.access_expires_at <= now
        ):
            return self.STATUS_EXPIRED
        return self.status


class GuestAccessEvent(models.Model):
    """Append-only audit trail of guest lifecycle events and guest requests."""

    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="guest_access_events",
    )
    project = models.ForeignKey(
        "Project",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="guest_access_events",
    )
    invite = models.ForeignKey(
        GuestInvite,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="events",
    )
    action = models.CharField(max_length=40, db_index=True)
    method = models.CharField(max_length=10, blank=True, default="")
    path = models.CharField(max_length=500, blank=True, default="")
    status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    detail = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.action} {self.path}"
