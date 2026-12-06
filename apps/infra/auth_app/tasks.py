#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Periodic auth_app tasks.

``probe_mail_delivery`` runs the no-send SMTP login probe every hour and records
it (``MailDeliveryAttempt`` with purpose ``probe``). A refused login used to be
noticed only when someone read the signup funnel, months later
(scitex-hub#1234). Now it is a CRITICAL log line and a countable row within the
hour, and ``manage.py check_mail_delivery`` reports it.
"""

from __future__ import annotations

from celery import shared_task


@shared_task(name="apps.infra.auth_app.tasks.probe_mail_delivery")
def probe_mail_delivery() -> dict:
    """Probe the mail backend (connect, STARTTLS, login; sends nothing)."""
    from apps.infra.auth_app.mail_delivery import probe_and_record

    probe = probe_and_record()
    return {"ok": probe.ok, "stage": probe.stage, "detail": probe.detail}
