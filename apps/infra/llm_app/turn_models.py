"""What the assistant keeps and allows for a restricted AI destination.

* :class:`AssistantTurnRecord` - one full turn (what was entered, what was
  sent, what came back), written by the server for destinations whose entry
  says ``"record_turns": true`` (``assistant.turn_record``).
* :class:`AssistantDestinationApproval` - one person's permission to use a
  destination whose entry says ``"requires_approval": true``
  (``assistant.approval``).
* :class:`AssistantRecordAccess` - who read which record (``turn_admin``).

Operator guide: ``docs/ops/assistant-restricted-destinations.md``.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class AssistantTurnRecord(models.Model):
    """One turn on a recording destination; no foreign key, on purpose.

    The person is kept as plain values and no conversation is referenced, so
    deleting a chat, a project or an account never removes a record. It is
    deleted when its retention period is over (``turn_retention``).
    """

    class Status(models.TextChoices):
        #: Also what a turn keeps when the server process died during it.
        STARTED = "started", "Started"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        INTERRUPTED = "interrupted", "Interrupted"

    #: The turn's id, shared with its ``AssistantStep`` rows.
    turn_id = models.UUIDField(default=uuid.uuid4, unique=True)
    user_id = models.BigIntegerField(db_index=True)
    username = models.CharField(max_length=150, db_index=True)
    destination_id = models.CharField(max_length=64, db_index=True)
    destination_label = models.CharField(max_length=60)
    provider = models.CharField(max_length=200)
    model = models.CharField(max_length=200)
    api_base = models.CharField(max_length=500)
    project_ref = models.CharField(max_length=300, blank=True, default="")
    #: The approval that allowed the turn, on a destination that needs one.
    #: Copied here: who approved the use and when stays readable after the
    #: account and its approval row are deleted, and goes with the record.
    approved_by_id = models.BigIntegerField(null=True, blank=True)
    approved_by = models.CharField(max_length=150, blank=True, default="")
    approved_at = models.DateTimeField(null=True, blank=True)
    #: What the user typed.
    prompt = models.TextField(blank=True, default="")
    #: One item per request to the model: ``messages`` as sent (earlier ones
    #: as references, ``assistant.record_history``), ``tools``
    #: (names offered), ``reply`` as received, ``error``, start and end.
    rounds = models.JSONField(default=list, blank=True)
    #: One item per tool call: name, arguments, status and the whole result
    #: (``rounds`` holds it as cut for the model).
    tool_calls = models.JSONField(default=list, blank=True)
    #: Attached images by SHA-256 (data URLs); messages refer to them.
    images = models.JSONField(default=dict, blank=True)
    #: The text shown to the user.
    reply = models.TextField(blank=True, default="")
    #: The scrubber changed something: the record differs there from what was sent.
    masked = models.BooleanField(default=False)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.STARTED, db_index=True
    )
    error = models.CharField(max_length=500, blank=True, default="")
    started_at = models.DateTimeField(default=timezone.now, db_index=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = "llm_app"
        ordering = ["-started_at", "-id"]
        permissions = [
            ("export_assistantturnrecord", "Can export assistant turn records")
        ]

    def __str__(self) -> str:
        # No name: this text stays in the admin log after the record is gone.
        return f"turn {self.turn_id} of user {self.user_id}"


class AssistantTurnText(models.Model):
    """One text of a turn, by hash, for later turns to refer to; it goes with
    the turn's record (``assistant.record_history``)."""

    record = models.ForeignKey(
        AssistantTurnRecord, on_delete=models.CASCADE, related_name="texts"
    )
    user_id = models.BigIntegerField()
    sha256 = models.CharField(max_length=64)
    text = models.TextField()

    class Meta:
        app_label = "llm_app"
        default_permissions = ()
        indexes = [
            models.Index(
                fields=["user_id", "sha256"], name="assistant_turn_text_lookup"
            )
        ]


class AssistantRecordAccess(models.Model):
    """One reading of one turn record; plain values, so it outlives the reader's
    account and the record. It holds nothing of the record's content."""

    class Action(models.TextChoices):
        VIEWED = "viewed", "Viewed"
        EXPORTED = "exported", "Exported"
        #: Shown inside another record, which refers to it.
        SHOWN = "shown", "Shown with another record"

    at = models.DateTimeField(default=timezone.now, db_index=True)
    reader_id = models.BigIntegerField(db_index=True)
    reader_name = models.CharField(max_length=150)
    action = models.CharField(max_length=16, choices=Action.choices)
    turn_id = models.UUIDField(db_index=True)
    #: Whose record it is, by number.
    person_id = models.BigIntegerField(db_index=True)

    class Meta:
        app_label = "llm_app"
        ordering = ["-at", "-id"]
        verbose_name_plural = "assistant record accesses"

    def __str__(self) -> str:
        return f"{self.action} turn {self.turn_id}"


class AssistantLimitedEmail(models.Model):
    """An address whose account was limited when it was deleted, as a keyed hash
    (``limited_emails``): signing up again with it gives a limited account."""

    email_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        app_label = "llm_app"
        default_permissions = ()


class AssistantAccountRule(models.Model):
    """What one account may use, whatever the destinations say (``approval``).

    Set for the accounts of outside people. An account without a row is an
    ordinary one.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="assistant_account_rule",
    )
    only_approved_destinations = models.BooleanField(
        default=True,
        help_text="The account can use no AI except the destinations it holds a "
        "valid approval for.",
    )
    updated_by_username = models.CharField(max_length=150, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "llm_app"
        # Whoever may approve may edit it (turn_admin.py).
        default_permissions = ()

    def __str__(self) -> str:
        # A number, not the name: this text stays in the admin log.
        return f"AI rule of user {self.user_id}"


class AssistantDestinationApproval(models.Model):
    """One person's approval for one destination.

    Holds only that the three points were confirmed on the signed paper form,
    never the form, a nationality or any other personal detail.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REVOKED = "revoked", "Revoked"

    CONFIRMATIONS = (
        "nationality_confirmed",
        "residence_confirmed",
        "not_specific_category_confirmed",
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="assistant_destination_approvals",
    )
    #: ``ChatDestination.id``: provider, model and address. A changed entry is
    #: another destination and needs its own approval.
    destination_id = models.CharField(max_length=64, db_index=True)
    destination_label = models.CharField(max_length=60, blank=True, default="")
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    nationality_confirmed = models.BooleanField(
        "Japanese nationality confirmed", default=False
    )
    residence_confirmed = models.BooleanField(
        "Residence in Japan confirmed", default=False
    )
    not_specific_category_confirmed = models.BooleanField(
        "Not a specific category person (特定類型非該当) confirmed", default=False
    )
    expires_at = models.DateTimeField(
        null=True, blank=True, help_text="Empty = no end date."
    )
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    #: Stays when the reviewer's own account is deleted.
    reviewed_by_username = models.CharField(max_length=150, blank=True, default="")

    class Meta:
        app_label = "llm_app"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "destination_id"],
                name="assistant_approval_one_per_user_destination",
            ),
            models.CheckConstraint(
                condition=~models.Q(status="approved")
                | models.Q(
                    nationality_confirmed=True,
                    residence_confirmed=True,
                    not_specific_category_confirmed=True,
                    reviewed_at__isnull=False,
                ),
                name="assistant_approval_needs_all_confirmations",
            ),
        ]
        permissions = [
            (
                "approve_assistantdestinationapproval",
                "Can approve and revoke the use of an AI destination",
            )
        ]

    def __str__(self) -> str:
        # A number, not the name: this text stays in the admin log.
        return f"user {self.user_id} / {self.destination_label} ({self.status})"

    def _decide(self, status: str, reviewer) -> None:
        self.status = status
        self.reviewed_by = reviewer
        self.reviewed_by_username = reviewer.get_username()
        self.reviewed_at = timezone.now()
        self.save()

    def approve(self, reviewer) -> None:
        """Approve; refused until all three points are confirmed."""
        if not all(getattr(self, name) for name in self.CONFIRMATIONS):
            raise ValidationError("All three points must be confirmed first.")
        if self.expires_at is not None and self.expires_at <= timezone.now():
            raise ValidationError("The end date has passed.")
        self._decide(self.Status.APPROVED, reviewer)

    def revoke(self, reviewer) -> None:
        self._decide(self.Status.REVOKED, reviewer)


# EOF
