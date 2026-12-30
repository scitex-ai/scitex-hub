#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: config/settings/settings_push.py
"""Notifications on a user's devices (apps/infra/push_app).

Star-imported by settings_shared. Setting it up: docs/ops/push-notifications.md.
"""

from __future__ import annotations

import base64
import os

from ._keeper_console import keeper_review_relay


def read_vapid_keys(environ=None) -> tuple[str, str]:
    """``(private key PEM, public key as browsers want it)``, or two "".

    The private key is read from the file named by
    ``SCITEX_HUB_PUSH_VAPID_KEY_FILE`` (mounted by Compose; never an inline
    value). Unset, or an empty file such as Compose's ``/dev/null`` default,
    means no key: notifications are off and the settings page says so. A file
    that is unreadable or not a P-256 private key stops the start. Key material
    never appears in errors.
    """
    env = os.environ if environ is None else environ
    path = env.get("SCITEX_HUB_PUSH_VAPID_KEY_FILE", "").strip()
    if not path:
        return "", ""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        PublicFormat,
        load_pem_private_key,
    )
    from django.core.exceptions import ImproperlyConfigured

    try:
        with open(path, encoding="utf-8") as fh:
            pem = fh.read().strip()
    except (OSError, UnicodeDecodeError):
        raise ImproperlyConfigured(
            "SCITEX_HUB_PUSH_VAPID_KEY_FILE is not readable"
        ) from None
    if not pem:
        return "", ""
    try:
        key = load_pem_private_key(pem.encode(), password=None)
    except (ValueError, TypeError):
        key = None
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(
        key.curve, ec.SECP256R1
    ):
        raise ImproperlyConfigured(
            "SCITEX_HUB_PUSH_VAPID_KEY_FILE must hold a P-256 private key (PEM)"
        )
    point = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return pem, base64.urlsafe_b64encode(point).rstrip(b"=").decode()


def vapid_contact(environ=None) -> str:
    """Who a push service may write to about our messages (it is required).

    ``SCITEX_HUB_PUSH_VAPID_CONTACT`` (``mailto:...`` or ``https://...``), or
    else this site's own https address.
    """
    env = os.environ if environ is None else environ
    return (
        env.get("SCITEX_HUB_PUSH_VAPID_CONTACT", "").strip()
        or env.get("SCITEX_HUB_SITE_URL", "").strip()
    )


PUSH_VAPID_PRIVATE_KEY, PUSH_VAPID_PUBLIC_KEY = read_vapid_keys()
PUSH_VAPID_CONTACT = vapid_contact()
if PUSH_VAPID_PRIVATE_KEY and not PUSH_VAPID_CONTACT.startswith(
    ("mailto:", "https://")
):
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured(
        "push notifications need SCITEX_HUB_PUSH_VAPID_CONTACT "
        "(mailto:... or https://...)"
    )

#: The push services browsers use: a host, or a leading dot for its subdomains.
#: The Hub calls no other address, whatever a browser says.
PUSH_SERVICE_HOSTS = [
    ".push.apple.com",  # Safari and Home Screen apps
    "fcm.googleapis.com",  # Chrome, Edge on Android, Brave, Opera
    ".push.services.mozilla.com",  # Firefox
    ".notify.windows.com",  # Edge on Windows
]

# ---------------------------------------
# Requests on the keeper's approval page
# ---------------------------------------
# OFF by default: each question may open an SSH login on the keeper host. Turn
# it on only when the keeper's owner agreed.
KEEPER_NOTIFY_ENABLED = os.getenv(
    "SCITEX_HUB_KEEPER_NOTIFY_ENABLED", ""
).strip().lower() in ("1", "true", "yes")
#: Never below 30: the keeper is asked at most twice a minute.
KEEPER_NOTIFY_INTERVAL_SECONDS = max(
    30, int(os.getenv("SCITEX_HUB_KEEPER_NOTIFY_INTERVAL_SECONDS") or 60)
)
#: The command the worker uses to ask; empty = the approval page's own command.
KEEPER_NOTIFY_RELAY = keeper_review_relay(
    os.getenv("SCITEX_HUB_KEEPER_NOTIFY_RELAY"),
    name="SCITEX_HUB_KEEPER_NOTIFY_RELAY",
)

# EOF
