"""Celery tasks: send one notification, ask the keeper, tidy."""

from __future__ import annotations

import logging
from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from .models import PushAnnouncement, PushSubscription

logger = logging.getLogger("scitex")

RETRIES = 3
#: Far longer than anything announced stays current (a keeper request: 1 hour).
KEEP_ANNOUNCEMENTS = timedelta(days=30)


@shared_task(
    bind=True,
    name="apps.infra.push_app.tasks.send_push",
    max_retries=RETRIES,
    ignore_result=True,
)
def send_push(self, device_pk: int, payload: dict, ttl: int):
    """Deliver one notification; a push service that is busy is tried again."""
    from .services.endpoints import endpoint_host
    from .services.sending import PushRefused, PushServiceBusy, send_to_device

    device = PushSubscription.objects.filter(pk=device_pk).first()
    if device is None:  # removed in the meantime
        return
    try:
        send_to_device(device, payload, ttl)
    except PushRefused as exc:
        logger.error(
            "push to device %s refused by %s: %s",
            device.public_id,
            endpoint_host(device.endpoint),
            exc,
        )
    except PushServiceBusy as exc:
        if self.request.retries >= RETRIES:
            logger.error(
                "push to device %s given up, %s: %s",
                device.public_id,
                endpoint_host(device.endpoint),
                exc,
            )
            return
        raise self.retry(countdown=20 * 2**self.request.retries) from None


@shared_task(
    name="apps.infra.push_app.tasks.announce_keeper_requests", ignore_result=True
)
def announce_keeper_requests():
    """Announce new requests on the keeper's page (services/keeper.py)."""
    from .services.keeper import announce_waiting_requests

    return announce_waiting_requests()


@shared_task(name="apps.infra.push_app.tasks.tidy_announcements", ignore_result=True)
def tidy_announcements():
    """Daily: forget what was announced long ago."""
    old = timezone.now() - KEEP_ANNOUNCEMENTS
    return PushAnnouncement.objects.filter(created_at__lt=old).delete()[0]
