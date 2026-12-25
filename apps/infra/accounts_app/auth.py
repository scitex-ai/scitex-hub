#!/usr/bin/env python3
# Timestamp: 2026-02-14
# File: apps/accounts_app/auth.py

"""API Key authentication helper for SciTeX Hub."""

from __future__ import annotations

from typing import Optional, Tuple

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from scitex_logging import getLogger

from config.settings.quotas import ABUSE_LIMITS as _ABUSE_LIMITS

from .models.api_key import APIKey

#: Credential-fact reasons a presented API key can fail with. These are
#: facts about the CREDENTIAL, never about the hub: a DB error or any other
#: hub-side failure propagates as an exception instead of mapping here.
KEY_INVALID = "invalid"
KEY_EXPIRED = "expired"
KEY_REVOKED = "revoked"
#: The client address has presented too many failing keys recently; the key
#: was not looked up at all.
KEY_THROTTLED = "throttled"

#: Failed key presentations one client address may make per window before
#: every further key from it is refused without a lookup. Generous enough for
#: a script with a stale key retrying, far too small to search a 256-bit key
#: space. Both are overridable in settings.
FAILED_KEY_LIMIT = int(_ABUSE_LIMITS["failed_key_limit"])
FAILED_KEY_WINDOW_SECONDS = int(_ABUSE_LIMITS["failed_key_window_seconds"])

#: Structured log for key failures. It carries the reason, the client
#: address and, for a key that exists, its display prefix — never the
#: presented value.
auth_log = getLogger("scitex_hub.api_key.auth")


def _limit() -> int:
    return int(getattr(settings, "API_KEY_FAILED_LIMIT", FAILED_KEY_LIMIT))


def _window() -> int:
    return int(
        getattr(settings, "API_KEY_FAILED_WINDOW_SECONDS", FAILED_KEY_WINDOW_SECONDS)
    )


def _failure_cache_key(client_ip: str) -> str:
    return f"api_key_failures:{client_ip}"


def _countable(client_ip: Optional[str]) -> bool:
    """An address failures can be counted against.

    ``"unknown"`` (no parseable peer) is not one: every such request would
    share a single bucket, and one client could lock all the others out.
    """
    from apps.client_ip import UNKNOWN_IP

    return bool(client_ip) and client_ip != UNKNOWN_IP


def _is_throttled(client_ip: Optional[str]) -> bool:
    if not _countable(client_ip):
        return False
    return int(cache.get(_failure_cache_key(client_ip), 0)) >= _limit()


def is_bearer_throttled(client_ip: Optional[str]) -> bool:
    """Whether ``client_ip`` presented too many failing bearers to be heard.

    Shared by API keys and OAuth access tokens (``api_caller``), so a client
    cannot guess one kind of credential while the other is throttled.
    """
    return _is_throttled(client_ip)


def _record_failure(client_ip: Optional[str], reason: str, prefix: str = "") -> None:
    count = None
    if _countable(client_ip):
        key = _failure_cache_key(client_ip)
        # add() starts the window only once; incr() never extends it.
        cache.add(key, 0, timeout=_window())
        try:
            count = cache.incr(key)
        except ValueError:  # expired between add() and incr()
            cache.set(key, 1, timeout=_window())
            count = 1
    auth_log.warning(
        "api key refused: reason=%s ip=%s key_prefix=%s failures=%s",
        reason,
        client_ip or "-",
        prefix or "-",
        count if count is not None else "-",
    )


def resolve_api_key(
    raw_key: str, client_ip: Optional[str] = None
) -> Tuple[Optional[APIKey], Optional[str]]:
    """Look up a raw ``scitex_…`` key and say WHY it fails when it does.

    Returns ``(api_key, None)`` for a usable key, else ``(None, reason)``
    where reason is one of ``KEY_INVALID`` (no such key or inactive owner), ``KEY_REVOKED``
    (the row exists but was deactivated), ``KEY_EXPIRED`` or
    ``KEY_THROTTLED`` (``client_ip`` presented too many failing keys within
    the window, so nothing was looked up). Every failure is logged without
    the key value and counted against ``client_ip`` when one is given.
    Does not touch ``last_used_at`` and does not catch database errors.
    """
    if _is_throttled(client_ip):
        auth_log.warning("api key refused: reason=%s ip=%s", KEY_THROTTLED, client_ip)
        return None, KEY_THROTTLED
    if not raw_key:
        return None, KEY_INVALID
    key_hash = APIKey.hash_key(raw_key)
    api_key = APIKey.objects.select_related("user").filter(key_hash=key_hash).first()
    if api_key is None:
        _record_failure(client_ip, KEY_INVALID)
        return None, KEY_INVALID
    if not api_key.is_active:
        _record_failure(client_ip, KEY_REVOKED, api_key.key_prefix)
        return None, KEY_REVOKED
    if api_key.expires_at and api_key.expires_at < timezone.now():
        _record_failure(client_ip, KEY_EXPIRED, api_key.key_prefix)
        return None, KEY_EXPIRED
    if not api_key.user.is_active:
        _record_failure(client_ip, KEY_INVALID, api_key.key_prefix)
        return None, KEY_INVALID
    return api_key, None


def authenticate_api_key(request) -> Optional[APIKey]:
    """Extract and validate API key from Authorization header.

    Expects: Authorization: Bearer scitex_xxxx...

    Parameters
    ----------
    request : HttpRequest
        Django request object.

    Returns
    -------
    APIKey or None
        Validated APIKey instance, or None if invalid/missing.
    """
    from apps.client_ip import get_client_ip

    auth_header = request.META.get("HTTP_AUTHORIZATION", "")
    if not auth_header.startswith("Bearer "):
        return None

    api_key, _reason = resolve_api_key(auth_header[7:], get_client_ip(request))
    if api_key is None:
        return None

    # Update last_used timestamp
    APIKey.objects.filter(pk=api_key.pk).update(last_used_at=timezone.now())

    return api_key


# EOF
