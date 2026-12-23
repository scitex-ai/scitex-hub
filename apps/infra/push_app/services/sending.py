"""One message to one device, over the standard Web Push protocol (VAPID)."""

from __future__ import annotations

import json

import requests
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from django.conf import settings
from django.utils import timezone
from py_vapid import Vapid02
from pywebpush import WebPushException, webpush

from ..models import PushSubscription
from .endpoints import endpoint_allowed

TIMEOUT_SECONDS = 10
GONE = (404, 410)


class PushServiceBusy(Exception):
    """No answer, or "later" (429, 5xx): worth another try."""


class PushRefused(Exception):
    """The push service will not take this message; another try is no use."""


class _NoRedirects(requests.Session):
    """A push service never redirects; following one would leave the allowed hosts."""

    def request(self, *args, **kwargs):
        kwargs["allow_redirects"] = False
        return super().request(*args, **kwargs)


def send_to_device(device: PushSubscription, payload: dict, ttl: int) -> bool:
    """Deliver *payload*; False when the device is gone (its row is deleted).

    Errors name the status or the kind of failure only: the endpoint and the
    service's own text stay out of the logs.
    """
    if not endpoint_allowed(device.endpoint):
        raise PushRefused("the endpoint is not a known push service")
    signer = Vapid02(
        load_pem_private_key(settings.PUSH_VAPID_PRIVATE_KEY.encode(), password=None)
    )
    try:
        with _NoRedirects() as session:
            webpush(
                {
                    "endpoint": device.endpoint,
                    "keys": {"p256dh": device.p256dh, "auth": device.auth},
                },
                json.dumps(payload, ensure_ascii=False),
                vapid_private_key=signer,
                vapid_claims={"sub": settings.PUSH_VAPID_CONTACT},
                headers={"urgency": "high"},
                ttl=ttl,
                timeout=TIMEOUT_SECONDS,
                requests_session=session,
            )
    except requests.RequestException as exc:
        raise PushServiceBusy(type(exc).__name__) from None
    except WebPushException as exc:
        status = exc.response.status_code if exc.response is not None else 0
        if status in GONE:
            device.delete()
            return False
        if status == 429 or status >= 500:
            raise PushServiceBusy(f"HTTP {status}") from None
        raise PushRefused(f"HTTP {status}") from None
    PushSubscription.objects.filter(pk=device.pk).update(last_success_at=timezone.now())
    return True
