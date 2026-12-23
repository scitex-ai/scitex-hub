"""Tell the administrators that a request waits on the keeper's approval page.

One poller for the whole site: a lock keeps two calls from ever running at the
same time, each call is short, and after a failure the next calls wait longer,
so that this never stands in the way of a person approving on the page. Off
unless ``KEEPER_NOTIFY_ENABLED`` is set. See docs/ops/push-notifications.md.
"""

from __future__ import annotations

import logging
import re
import uuid
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from .notify import notify_user, push_ready

logger = logging.getLogger("scitex")

CALL_TIMEOUT_SECONDS = 8
#: Longer than a call can take; it only matters when a worker dies in one.
LOCK_SECONDS = 60
#: Requests wait 60 minutes, so a keeper that is back is asked in time.
LONGEST_WAIT_SECONDS = 15 * 60
#: How long a request waits on the keeper: later the message is of no use.
REQUEST_LIFE_SECONDS = 60 * 60

LOCK = "push:keeper:lock"
WAIT = "push:keeper:wait"
FAILURES = "push:keeper:failures"

_REQUEST_ID = re.compile(r"g-[0-9]{14}-[0-9a-f]{8}")


class KeeperSilent(Exception):
    """The keeper gave no usable answer."""


def _relay() -> list | None:
    return settings.KEEPER_NOTIFY_RELAY or settings.SCITEX_SECURITY_KEEPER_REVIEW_RELAY


def _socket() -> str | None:
    return getattr(settings, "SCITEX_SECURITY_KEEPER_REVIEW_SOCKET", None)


def keeper_notifies() -> bool:
    """True when requests on the keeper are announced on devices."""
    return bool(
        settings.KEEPER_NOTIFY_ENABLED and push_ready() and (_relay() or _socket())
    )


def waiting_request_ids(timeout: float = CALL_TIMEOUT_SECONDS) -> list[str]:
    """The ids of the requests that wait for an approval now.

    The only place that knows where this comes from. Today it asks the keeper
    the question the approval page asks; when the keeper can tell the Hub by
    itself, replace this function.
    """
    from scitex_security.secret._common import SecretError
    from scitex_security.secret._grant_client import call, call_relay

    question = {"op": "review.pending", "agent": "operator-notify"}
    relay = _relay()
    try:
        if relay:
            answer = call_relay(
                list(relay), question, timeout=timeout, attempts=1
            )
        else:
            answer = call(Path(_socket()), question, timeout=timeout)
    except (SecretError, OSError) as exc:
        raise KeeperSilent(str(exc)) from None
    grants = answer.get("grants")
    ids = [
        grant.get("id") if isinstance(grant, dict) else None
        for grant in (grants if isinstance(grants, list) else [None])
    ]
    if not all(isinstance(i, str) and _REQUEST_ID.fullmatch(i) for i in ids):
        raise KeeperSilent("the answer is not a list of requests")
    return ids


def _administrators() -> list:
    """The people who may approve and have a device to be told on."""
    return list(
        get_user_model()
        .objects.filter(
            is_active=True, is_superuser=True, push_subscriptions__isnull=False
        )
        .distinct()
    )


def _wait_longer(reason: KeeperSilent) -> None:
    failures = cache.get(FAILURES, 0) + 1
    wait = min(
        settings.KEEPER_NOTIFY_INTERVAL_SECONDS * 2 ** min(failures, 10),
        LONGEST_WAIT_SECONDS,
    )
    cache.set(FAILURES, failures, timeout=24 * 60 * 60)
    cache.set(WAIT, True, timeout=wait)
    if failures == 1:  # one line for an outage, not one per try
        logger.warning("keeper notifications: no answer, asking less often: %s", reason)


def announce_waiting_requests() -> str:
    """Ask the keeper once and announce what is new. Says what happened."""
    if not keeper_notifies():
        return "off"
    administrators = _administrators()
    if not administrators:
        return "no device"
    token = uuid.uuid4().hex
    if not cache.add(LOCK, token, timeout=LOCK_SECONDS):
        return "already asking"
    try:
        if cache.get(WAIT):
            return "waiting after a failure"
        try:
            ids = waiting_request_ids()
        except KeeperSilent as exc:
            _wait_longer(exc)
            return "no answer"
    finally:
        if cache.get(LOCK) == token:
            cache.delete(LOCK)
    if cache.get(FAILURES):
        cache.delete(FAILURES)
        logger.info("keeper notifications: the keeper answers again")
    told = [
        notify_user(
            person,
            title="SciTeX",
            body=_("A request is waiting for your approval."),
            url=reverse("scitex_security_keeper:review"),
            key=f"keeper:{request_id}",
            tag="keeper",
            ttl=REQUEST_LIFE_SECONDS,
        )
        for request_id in ids
        for person in administrators
    ]
    return f"announced {sum(told)}"
