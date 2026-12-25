"""Periodic error-store tasks: daily digest and 90-day retention."""

from __future__ import annotations

from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone


def purge_old_errors(now=None) -> dict:
    """Delete events and groups older than ``ERRORS_RETENTION_DAYS`` (90)."""
    from .models import ErrorEvent, ErrorGroup

    now = now or timezone.now()
    cutoff = now - timedelta(days=int(getattr(settings, "ERRORS_RETENTION_DAYS", 90)))
    events, _ = ErrorEvent.objects.filter(timestamp__lt=cutoff).delete()
    groups, _ = ErrorGroup.objects.filter(last_seen__lt=cutoff).delete()
    return {"events": events, "groups": groups}


@shared_task(name="apps.infra.errors_app.tasks.purge_old_errors_task")
def purge_old_errors_task() -> dict:
    return purge_old_errors()


@shared_task(name="apps.infra.errors_app.tasks.send_error_digest")
def send_error_digest() -> bool:
    from .notify import send_digest

    return send_digest()
