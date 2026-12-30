#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: src/scitex_hub/_mcp_tools/_onsite_auth.py
"""On-site request signing and verification (HMAC), re-exported by ``api``."""

import hashlib
import hmac
import os
import time
from typing import Optional

# ── On-site auth (HMAC) ────────────────────────────────────────────────
# Canonical, single-source signing AND verification primitives, used by
# BOTH the MCP client (this module, the sender — see
# ``_build_auth_headers``) and the Django ``OnSiteAuthMiddleware``
# (the verifier, ``apps/infra/project_app/middleware_onsite_auth.py``,
# which calls ``verify_onsite`` from here). Keeping signer and verifier
# in one module is what makes them unable to drift.
#
# This replaces the previous plaintext-username-plus-internal-IP model,
# in which any request could forge ``X-SciTeX-OnSite: <username>`` and be
# authenticated as that user. That IP check was not a boundary at all:
# the middleware derived the "client IP" from
# ``X-Forwarded-For.split(",")[0]`` — the leftmost element, which is
# exactly the part the CLIENT writes (nginx *appends* the real peer via
# ``$proxy_add_x_forwarded_for``), so a public request carrying
# ``X-Forwarded-For: 127.0.0.1`` passed it. A signature made with the
# claimed user's own derived key (``derive_onsite_key``) is now the only
# trust signal; the master secret itself is never handed to agents.
ONSITE_USER_HEADER = "X-SciTeX-OnSite"
ONSITE_SIG_HEADER = "X-SciTeX-OnSite-Sig"
ONSITE_TS_HEADER = "X-SciTeX-OnSite-Ts"
ONSITE_EPOCH_HEADER = "X-SciTeX-OnSite-Key-Epoch"

# Env var carrying the server's MASTER on-site secret (read into Django
# settings as ``ONSITE_AUTH_SECRET``). The master never leaves the server:
# it is not written into any user-visible file and is stripped from the
# environment of user shells. Agents receive only a per-user key derived
# from it (``derive_onsite_key``), which cannot sign for anyone else.
ONSITE_SECRET_ENV = "SCITEX_HUB_ONSITE_SECRET"

# Env vars carrying the per-user derived key and its issue epoch inside a
# user's terminal session (see ``issue_onsite_credentials``).
ONSITE_KEY_ENV = "SCITEX_HUB_ONSITE_KEY"
ONSITE_KEY_EPOCH_ENV = "SCITEX_HUB_ONSITE_KEY_EPOCH"

# Audience / version tag bound into both the key derivation and every
# signed request, so these keys cannot be replayed into another HMAC use
# of the same master.
ONSITE_AUDIENCE = "scitex-hub-onsite-v2"

# Replay window for a single request, seconds.
ONSITE_MAX_SKEW_SECONDS = 300

# Key lifetime: a derived key is bound to the day it was issued and is
# refused once it is older than ``ONSITE_KEY_MAX_AGE_DAYS``. Every new
# terminal session is issued a fresh key.
ONSITE_KEY_PERIOD_SECONDS = 86400
ONSITE_KEY_MAX_AGE_DAYS = 14


def current_key_epoch(now: Optional[float] = None) -> int:
    """Issue epoch (whole days since the Unix epoch) for a new key."""
    return int((time.time() if now is None else now) // ONSITE_KEY_PERIOD_SECONDS)


def derive_onsite_key(master: str, username: str, epoch: int) -> str:
    """Per-user on-site key: ``HMAC(master, audience|username|epoch)``.

    Holding this key lets an agent sign requests for ``username`` only,
    and only until the key ages out; it reveals nothing about the master.
    """
    message = f"{ONSITE_AUDIENCE}|key|{username}|{int(epoch)}"
    return hmac.new(
        master.encode("utf-8"), message.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def onsite_message(username: str, epoch: int, timestamp: str) -> str:
    """Canonical signing payload for an on-site request."""
    return f"{ONSITE_AUDIENCE}|req|{username}|{int(epoch)}|{timestamp}"


def sign_onsite(username: str, epoch: int, timestamp: str, key: str) -> str:
    """HMAC-SHA256 hex digest binding a request to (username, epoch, ts).

    ``key`` is the PER-USER derived key, never the master. ``timestamp``
    is signed as the exact string transmitted on the wire so the verifier
    can recompute it without any normalization ambiguity.
    """
    return hmac.new(
        key.encode("utf-8"),
        onsite_message(username, epoch, timestamp).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def wsgi_meta_key(header: str) -> str:
    """``X-SciTeX-OnSite-Sig`` -> ``HTTP_X_SCITEX_ONSITE_SIG``.

    Derived from the header constants so the verifier can never read a
    different header than the signer writes.
    """
    return "HTTP_" + header.upper().replace("-", "_")


def verify_onsite(
    meta,
    master: str,
    now: Optional[float] = None,
    max_skew: int = ONSITE_MAX_SKEW_SECONDS,
    max_key_age_days: int = ONSITE_KEY_MAX_AGE_DAYS,
) -> Optional[str]:
    """Verify on-site auth headers; return the username, or ``None``.

    The verifier re-derives the key for the CLAIMED username from the
    master, so a key issued to one user can never authenticate another.
    Returns the username ONLY when the request carries a fresh, correctly
    signed header set with a key that has not aged out. Every failure path
    returns ``None`` (fail closed), including an empty ``master``.
    """
    if not master:
        return None

    username = meta.get(wsgi_meta_key(ONSITE_USER_HEADER))
    signature = meta.get(wsgi_meta_key(ONSITE_SIG_HEADER))
    timestamp = meta.get(wsgi_meta_key(ONSITE_TS_HEADER))
    epoch_raw = meta.get(wsgi_meta_key(ONSITE_EPOCH_HEADER))
    if not username or not signature or not timestamp or not epoch_raw:
        return None

    try:
        issued_at = float(timestamp)
        epoch = int(epoch_raw)
    except (TypeError, ValueError):
        return None

    reference = time.time() if now is None else now
    if abs(reference - issued_at) > max_skew:
        return None
    age_days = current_key_epoch(reference) - epoch
    if age_days < 0 or age_days > max_key_age_days:
        return None

    key = derive_onsite_key(master, username, epoch)
    expected = sign_onsite(username, epoch, timestamp, key)
    if not hmac.compare_digest(expected, signature):
        return None

    return username


def issue_onsite_credentials(
    username: str, master: Optional[str] = None, now: Optional[float] = None
) -> dict[str, str]:
    """Per-user on-site credentials for ONE terminal session's environment.

    Returns ``{}`` when no master is configured (on-site auth disabled) or
    no username is given. The result is meant for a process environment,
    never for a file in the user's project or home directory.
    """
    master = os.environ.get(ONSITE_SECRET_ENV, "") if master is None else master
    if not master or not username:
        return {}
    epoch = current_key_epoch(now)
    return {
        ONSITE_KEY_ENV: derive_onsite_key(master, username, epoch),
        ONSITE_KEY_EPOCH_ENV: str(epoch),
    }


def onsite_headers(
    username: str, key: str, epoch: int, now: Optional[float] = None
) -> dict:
    """Signed on-site auth headers for one outbound request."""
    timestamp = str(int(time.time() if now is None else now))
    return {
        ONSITE_USER_HEADER: username,
        ONSITE_TS_HEADER: timestamp,
        ONSITE_EPOCH_HEADER: str(int(epoch)),
        ONSITE_SIG_HEADER: sign_onsite(username, epoch, timestamp, key),
    }


__all__ = [
    "ONSITE_USER_HEADER",
    "ONSITE_SIG_HEADER",
    "ONSITE_TS_HEADER",
    "ONSITE_EPOCH_HEADER",
    "ONSITE_SECRET_ENV",
    "ONSITE_KEY_ENV",
    "ONSITE_KEY_EPOCH_ENV",
    "ONSITE_AUDIENCE",
    "ONSITE_MAX_SKEW_SECONDS",
    "ONSITE_KEY_PERIOD_SECONDS",
    "ONSITE_KEY_MAX_AGE_DAYS",
    "current_key_epoch",
    "derive_onsite_key",
    "onsite_message",
    "sign_onsite",
    "wsgi_meta_key",
    "verify_onsite",
    "issue_onsite_credentials",
    "onsite_headers",
]

# EOF
