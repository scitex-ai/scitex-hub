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

#: ``forget_old_logins`` deletes this many rows at once, so many times a run.
LOGIN_PART = 5_000
LOGIN_PARTS_PER_RUN = 40


@shared_task(name="apps.infra.auth_app.tasks.probe_mail_delivery")
def probe_mail_delivery() -> dict:
    """Probe the mail backend (connect, STARTTLS, login; sends nothing)."""
    from apps.infra.auth_app.mail_delivery import probe_and_record

    probe = probe_and_record()
    return {"ok": probe.ok, "stage": probe.stage, "detail": probe.detail}


@shared_task(name="apps.infra.auth_app.tasks.expire_unused_connector_clients")
def expire_unused_connector_clients() -> int:
    """Delete self-registered MCP connector clients unused for 30 days."""
    from apps.infra.auth_app.oauth_connectors.service import expire_unused

    return expire_unused()


@shared_task(name="apps.infra.auth_app.tasks.clear_expired_sessions")
def clear_expired_sessions() -> int:
    """Delete expired rows from ``django_session``; how many were deleted.

    Sessions persist in the database (``cached_db``, see
    config/settings/_session_store.py), and Django never deletes an expired
    row on its own -- this is ``manage.py clearsessions``, run daily by beat.
    """
    from django.contrib.sessions.models import Session
    from django.core.management import call_command
    from django.utils import timezone

    expired = Session.objects.filter(expire_date__lt=timezone.now()).count()
    call_command("clearsessions")
    return expired


@shared_task(name="apps.infra.auth_app.tasks.forget_old_logins")
def forget_old_logins() -> int:
    """Delete login history older than ``LOGIN_HISTORY_DAYS``; how many rows.

    The privacy policy keeps it for one year. The oldest rows go first, a part
    at a time, so that no run holds the table for long; the next run goes on.
    """
    from datetime import timedelta

    from django.conf import settings
    from django.utils import timezone

    from apps.infra.auth_app.models import LoginHistory

    cutoff = timezone.now() - timedelta(days=settings.LOGIN_HISTORY_DAYS)
    old = LoginHistory.objects.filter(timestamp__lt=cutoff).order_by("timestamp")
    forgotten = 0
    for _ in range(LOGIN_PARTS_PER_RUN):
        part = list(old.values_list("pk", flat=True)[:LOGIN_PART])
        forgotten += LoginHistory.objects.filter(pk__in=part).delete()[0]
        if len(part) < LOGIN_PART:
            break
    return forgotten
