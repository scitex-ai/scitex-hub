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
