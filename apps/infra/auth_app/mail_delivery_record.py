#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The durable record of account-mail sends (table only).

Written by ``apps.infra.auth_app.mail_delivery``; re-exported from
``apps.infra.auth_app.models`` so Django's app registry sees it.
"""

from django.db import models


class MailDeliveryAttempt(models.Model):
    """One account-mail send (or no-send login probe) and how it ended.

    Stores the recipient's DOMAIN only, never the address, and a reason class
    plus SMTP code, never the server's free-text reply. This is what lets
    anyone answer "are verification mails going out?" from the database, after
    the log files of an earlier container are gone (scitex-hub#1234 follow-up).
    """

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    #: signup / password_reset / email_change / probe
    purpose = models.CharField(max_length=32, db_index=True)
    ok = models.BooleanField()
    #: "sent", "login refused", "timeout", "recipient refused", ...
    reason = models.CharField(max_length=64, blank=True)
    smtp_code = models.PositiveSmallIntegerField(null=True, blank=True)
    tries = models.PositiveSmallIntegerField(default=1)
    recipient_domain = models.CharField(max_length=255, blank=True)

    class Meta:
        app_label = "auth_app"
        verbose_name = "Mail delivery attempt"
        verbose_name_plural = "Mail delivery attempts"
        ordering = ["-created_at"]

    def __str__(self):
        state = "ok" if self.ok else f"FAILED ({self.reason})"
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.purpose} {state}"
