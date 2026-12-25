"""Which subscriptions the Hub accepts and sends to.

The endpoint is an address chosen by the browser, so a request may name any
address. Only https addresses of the push services browsers use are accepted
(``settings.PUSH_SERVICE_HOSTS``); this is checked when a device is added and
again before every send.
"""

from __future__ import annotations

import base64
import binascii
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric import ec
from django.conf import settings

MAX_ENDPOINT = 2000


def endpoint_host(endpoint: str) -> str:
    """The push service's host, for logs: the full endpoint is a secret address."""
    return urlsplit(endpoint).hostname or ""


def endpoint_allowed(endpoint: str) -> bool:
    if (
        len(endpoint) > MAX_ENDPOINT
        or not endpoint.isascii()
        or not endpoint.isprintable()
        or " " in endpoint
        or "\\" in endpoint
    ):
        return False
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError:
        return False
    if parts.scheme != "https" or not parts.hostname or "@" in parts.netloc:
        return False
    address = parts.hostname if port in (None, 443) else f"{parts.hostname}:{port}"
    return any(
        address.endswith(allowed) if allowed.startswith(".") else address == allowed
        for allowed in settings.PUSH_SERVICE_HOSTS
    )


def _decoded(value: str) -> bytes:
    try:
        return base64.b64decode(
            value + "=" * (-len(value) % 4), altchars=b"-_", validate=True
        )
    except (binascii.Error, ValueError):
        return b""


def device_key_valid(p256dh: str) -> bool:
    """An uncompressed point on P-256, as browsers give it."""
    point = _decoded(p256dh)
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
    except ValueError:
        return False
    return len(point) == 65


def auth_valid(auth: str) -> bool:
    return len(_decoded(auth)) == 16
