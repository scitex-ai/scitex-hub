#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The ledger of official notices sent to users (table only).

One row per (notice, address). It is what makes a broadcast idempotent: a rerun
after a crash, a throttled partial run or a deliberate second run skips every
address already marked ``sent``. Re-exported from ``apps.infra.auth_app.models``
so Django's app registry sees the table.

Unlike ``MailDeliveryAttempt`` (domain only, for counting), this row keeps the
address: "did this person receive the notice before the effective date?" is a
question the operator must be able to answer about a named account.
"""

from django.conf import settings
from django.db import models


class UserNoticeDelivery(models.Model):
    """One official notice to one address, and how its send ended."""

    STATUS_SENDING = "sending"
    STATUS_SENT = "sent"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = [
        (STATUS_SENDING, "Sending"),
        (STATUS_SENT, "Sent"),
        (STATUS_FAILED, "Failed"),
    ]

    notice_id = models.CharField(max_length=64, db_index=True)
    #: Lower-cased recipient address.
    email = models.CharField(max_length=254)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="notice_deliveries",
    )
    #: A review copy sent with ``--to``; never counts as the user being notified.
    is_demo = models.BooleanField(default=False)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES)
    reason = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = "auth_app"
        verbose_name = "User notice delivery"
        verbose_name_plural = "User notice deliveries"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["notice_id", "email"],
                condition=models.Q(is_demo=False),
                name="user_notice_once_per_address",
            )
        ]

    def __str__(self):
        demo = " (demo)" if self.is_demo else ""
        return f"{self.notice_id} -> {self.email}: {self.status}{demo}"
