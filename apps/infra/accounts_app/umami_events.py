#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Server-side Umami events for the signup-to-purchase funnel.

WHY SERVER SIDE. The funnel used to be measured only by ``umami.track(...)``
calls in page JavaScript. Measured on prod (2026-12-01..15): 1 ``sign_up``
event against more real signups, and no project / compile / API-key event at
all. The browser call fired on ONE page (the e-mail code page), so a Google or
ORCID signup — which never renders that page — a guest upgrade, or any
browser that blocks the tracker script left no trace. Facts the server has
already committed are therefore sent by the server.

HOW. ``track()`` validates the name against :mod:`.funnel_events`, strips the
properties to coarse values, and registers the send with
``transaction.on_commit`` so a rolled-back signup is never counted. The POST
itself runs on a short-lived daemon thread with a short timeout; every error
is logged and swallowed. Nothing here can slow down or fail a request.

CONFIGURATION is the tracker's own: ``UMAMI_WEBSITE_ID`` and
``UMAMI_SCRIPT_URL`` (``SCITEX_HUB_UMAMI_WEBSITE_ID`` /
``SCITEX_HUB_UMAMI_SCRIPT_URL``). The collector is ``api/send`` next to the
script (the hostname from ``SITE_URL``). No website id or script URL →
no-op (tests, dev). An address in Umami's ``IGNORE_IP`` that matches the hub
server would silently drop these events.

PRIVACY. No username, e-mail, project name, id, key or IP is ever sent: the
page URL is a fixed ``/funnel/<event>``, properties are reduced to booleans,
numbers and short lowercase slugs, no client IP is forwarded, and an account
with ``analytics_opt_out`` set sends nothing. Every server event shares the
hub's own Umami session, so Umami counts EVENTS, not visitors, for them.
"""

from __future__ import annotations

import functools
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from urllib.parse import urljoin, urlparse

from django.conf import settings
from django.db import transaction

from .funnel_events import ALL_EVENTS, FIRST_COMPILE

logger = logging.getLogger(__name__)

#: Umami drops requests whose User-Agent looks like a bot (``isbot``), which
#: includes Python's default ``Python-urllib/3.x``. A plain browser string.
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
TIMEOUT_SECONDS = 3.0

_KEY = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,31}$")

_live: set[threading.Thread] = set()
_recent_names: deque[str] = deque(maxlen=32)
_lock = threading.Lock()


# ------------------------------------------------------------------ config


def _endpoint() -> str:
    """The collector URL, or "" when Umami is not configured."""
    script = (getattr(settings, "UMAMI_SCRIPT_URL", "") or "").strip()
    url = urljoin(script, "api/send") if script else ""
    return url if urlparse(url).scheme in ("http", "https") else ""


def _hostname() -> str:
    return urlparse(getattr(settings, "SITE_URL", "") or "").hostname or ""


def _website_id() -> str:
    return (getattr(settings, "UMAMI_WEBSITE_ID", "") or "").strip()


def is_configured() -> bool:
    return bool(_website_id() and _endpoint())


# ------------------------------------------------------------------ privacy


def _coarse(data) -> dict:
    """Keep only short, non-identifying values: bools, numbers, lowercase slugs."""
    out = {}
    for key, value in (data or {}).items():
        if not isinstance(key, str) or not _KEY.match(key):
            continue
        if isinstance(value, bool) or (
            isinstance(value, (int, float)) and not isinstance(value, bool)
        ):
            out[key] = value
        elif isinstance(value, str) and _SLUG.match(value):
            out[key] = value
    return out


def _opted_out(user) -> bool:
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    try:
        return bool(user.profile.analytics_opt_out)
    except Exception:
        return False


# ------------------------------------------------------------------ transport


def _send(endpoint: str, payload: dict) -> bool:
    """POST one event. Never raises; True only on a 2xx answer."""
    try:
        request = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            ok = 200 <= getattr(response, "status", 200) < 300
    except urllib.error.HTTPError as exc:
        logger.warning("Umami event not recorded: HTTP %s", exc.code)
        return False
    except Exception as exc:  # network down, DNS, timeout, anything
        logger.warning("Umami event not recorded: %s", exc.__class__.__name__)
        return False
    if not ok:
        logger.warning("Umami event not recorded: unexpected status")
    return ok


def _run(endpoint: str, payload: dict) -> None:
    try:
        _send(endpoint, payload)
    except Exception:  # pragma: no cover - _send already swallows
        logger.exception("Umami sender failed")
    finally:
        with _lock:
            _live.discard(threading.current_thread())


def _dispatch(endpoint: str, payload: dict) -> None:
    """Send on a daemon thread so the request (or commit) never waits."""
    try:
        thread = threading.Thread(
            target=_run,
            args=(endpoint, payload),
            name=f"umami-event-{payload['payload']['name']}",
            daemon=True,
        )
        with _lock:
            _live.add(thread)
            _recent_names.append(thread.name)
        thread.start()
    except Exception:
        logger.exception("Umami event could not be dispatched")


def drain(timeout: float = 5.0) -> bool:
    """Wait for in-flight sends (tests, graceful shutdown). True when none remain."""
    deadline = time.monotonic() + timeout
    while True:
        with _lock:
            pending = list(_live)
        if not pending:
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        pending[0].join(remaining)


def last_sender_thread_names() -> list[str]:
    with _lock:
        return list(_recent_names)


# ------------------------------------------------------------------ API


def track(event: str, data: dict | None = None, *, user=None) -> bool:
    """Queue one funnel event for after the current transaction commits.

    Returns True when an event was scheduled, False when it was skipped
    (unknown name, Umami not configured, account opted out). Never raises.
    """
    try:
        if event not in ALL_EVENTS:
            logger.warning("Refusing unknown Umami funnel event %r", event)
            return False
        website = _website_id()
        endpoint = _endpoint()
        if not website or not endpoint:
            return False
        if _opted_out(user):
            return False
        payload = {
            "type": "event",
            # A fixed page path: a request path could carry a username.
            "payload": dict(
                website=website,
                hostname=_hostname(),
                url=f"/funnel/{event}",
                name=event,
                data=_coarse(data),
            ),
        }
        transaction.on_commit(
            functools.partial(_dispatch, endpoint, payload), robust=True
        )
        return True
    except Exception:
        logger.exception("Umami funnel event %r not scheduled", event)
        return False


def record_first_compile(user, *, kind: str = "full") -> bool:
    """Send ``first_compile`` the first time this account compiles successfully.

    The claim is one conditional UPDATE (``first_compile_at IS NULL``), so two
    concurrent compiles cannot both win. Returns True for the winning call.
    """
    try:
        if user is None or not getattr(user, "pk", None):
            return False
        from django.utils import timezone

        from .models import UserProfile

        won = UserProfile.objects.filter(
            user_id=user.pk, first_compile_at__isnull=True
        ).update(first_compile_at=timezone.now())
        if won:
            track(FIRST_COMPILE, {"kind": kind}, user=user)
        return bool(won)
    except Exception:
        logger.exception("first_compile not recorded")
        return False


def track_page_view(event: str):
    """Decorator: send ``event`` when the wrapped view serves its page (GET 200)."""

    def decorate(view):
        @functools.wraps(view)
        def wrapped(request, *args, **kwargs):
            response = view(request, *args, **kwargs)
            try:
                if (
                    request.method == "GET"
                    and getattr(response, "status_code", 0) == 200
                ):
                    user = getattr(request, "user", None)
                    signed_in = bool(getattr(user, "is_authenticated", False))
                    track(event, {"signed_in": signed_in}, user=user)
            except Exception:
                logger.exception("Umami page event %r not recorded", event)
            return response

        wrapped.funnel_event = event
        return wrapped

    return decorate


__all__ = [
    "USER_AGENT",
    "drain",
    "is_configured",
    "last_sender_thread_names",
    "record_first_compile",
    "track",
    "track_page_view",
]

# EOF
