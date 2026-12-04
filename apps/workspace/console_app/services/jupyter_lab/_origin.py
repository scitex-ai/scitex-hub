"""Own origin for JupyterLab (design 6): hand-off token, session cookie, per-request check.

Notebook pages are served from ``<label>.<NB_DOMAIN>``, a separate site with
one host per session, so hub cookies never reach notebook code (CodeQL
14640). The hub hands a signed-in user over with a short-lived, single-use
token; the gateway turns it into a host-only cookie bound to that session and
user, and re-checks the session on every request.

Signing uses a dedicated key, ``SCITEX_HUB_JUPYTER_HANDOFF_KEY`` (>= 32
chars), never ``SECRET_KEY``: a notebook-side leak must not forge hub
sessions, and the reverse.
"""

from __future__ import annotations

import re
import secrets
import time
from dataclasses import dataclass

from django.core import signing
from django.core.cache import cache
from django.db import transaction

from ._isolation import JupyterNotIsolated, is_isolated_row
from ._settings import _raw

HANDOFF_TTL = 60  # seconds a hand-off token is valid
COOKIE_NAME = "__Host-nb"
HANDOFF_SALT = "scitex.jupyter.handoff.v1"
COOKIE_SALT = "scitex.jupyter.cookie.v1"
LABEL_RE = re.compile(r"\A[0-9a-f]{26}\Z")
MEMBERSHIP_TTL = 10  # seconds a membership check is reused per (service, user)


class OriginRefused(Exception):
    """The request may not reach the session (the gateway answers 403)."""


def handoff_key() -> str:
    key = _raw("HANDOFF_KEY")
    if len(key) < 32:
        raise JupyterNotIsolated(
            "JupyterLab is disabled: SCITEX_HUB_JUPYTER_HANDOFF_KEY is missing or shorter than 32 characters"
        )
    return key


def session_host(label: str, nb_domain: str) -> str:
    if not LABEL_RE.match(label or ""):
        raise OriginRefused("bad label")
    return f"{label}.{nb_domain}"


def label_from_host(host: str, nb_domain: str) -> str:
    """The session label from a ``Host`` header, or refuse."""
    host = (host or "").split(":", 1)[0].lower()
    suffix = "." + nb_domain
    if not host.endswith(suffix):
        raise OriginRefused("host is not a notebook session host")
    label = host[: -len(suffix)]
    if not LABEL_RE.match(label):
        raise OriginRefused("bad label")
    return label


# -- hand-off token (hub -> gateway, top-level form POST, single use) -----------


def mint_handoff(service, user) -> str:
    """A signed 60 s token; its nonce is stored on the session row (one pending
    hand-off per session; a newer one replaces it). The database is shared by
    the hub and the gateway by construction, unlike a per-process cache."""
    from apps.workspace.console_app.models import ProjectService

    nonce = secrets.token_urlsafe(24)
    with transaction.atomic():
        row = ProjectService.objects.select_for_update().get(pk=service.pk)
        row.config = {**(row.config or {}), "handoff_nonce": nonce}
        row.save(update_fields=["config"])
    payload = {
        "sid": str(service.service_id),
        "uid": user.pk,
        "label": service.config["origin_label"],
        "nonce": nonce,
    }
    return signing.dumps(payload, key=handoff_key(), salt=HANDOFF_SALT, compress=True)


def redeem_handoff(token: str, label: str) -> dict:
    """Verify signature, age (60 s), host label and single use; return the payload."""
    try:
        payload = signing.loads(
            token, key=handoff_key(), salt=HANDOFF_SALT, max_age=HANDOFF_TTL
        )
    except signing.SignatureExpired:
        raise OriginRefused("hand-off token expired") from None
    except signing.BadSignature:
        raise OriginRefused("hand-off token invalid") from None
    if payload.get("label") != label:
        raise OriginRefused("hand-off token is for another session")
    # Single use: consume the row's pending nonce under a row lock.
    from apps.workspace.console_app.models import ProjectService

    nonce = str(payload.get("nonce", ""))
    with transaction.atomic():
        row = (
            ProjectService.objects.select_for_update()
            .filter(service_id=payload.get("sid"))
            .first()
        )
        config = dict(row.config or {}) if row is not None else {}
        if not nonce or config.get("handoff_nonce") != nonce:
            raise OriginRefused("hand-off token already used")
        config.pop("handoff_nonce")
        row.config = config
        row.save(update_fields=["config"])
    return payload


# -- session cookie (gateway, host-only, bound to session + user) ---------------


def mint_cookie(payload: dict, job_seconds: int) -> tuple[str, int]:
    """Cookie value and max-age for a redeemed hand-off."""
    value = signing.dumps(
        {"sid": payload["sid"], "uid": payload["uid"], "label": payload["label"]},
        key=handoff_key(),
        salt=COOKIE_SALT,
    )
    return value, max(60, int(job_seconds))


def read_cookie(value: str, label: str, max_age: int) -> dict:
    try:
        data = signing.loads(
            value, key=handoff_key(), salt=COOKIE_SALT, max_age=max_age
        )
    except signing.BadSignature:
        raise OriginRefused("no valid session cookie") from None
    if data.get("label") != label:
        raise OriginRefused("cookie is for another session")
    return data


# -- per-request session check ------------------------------------------------------


@dataclass(frozen=True)
class SessionTarget:
    service_id: str
    socket_path: str
    token: str


def check_session(service, uid: int, label: str) -> SessionTarget:
    """The row must be an active isolated session, for this host, of this user,
    who must still be the owner or a member. Raises :class:`OriginRefused`."""
    from ._access import ACTIVE, has_project_access

    if service is None or service.status not in ACTIVE or not is_isolated_row(service):
        raise OriginRefused("session is not active")
    config = service.config or {}
    if config.get("origin_label") != label:
        raise OriginRefused("session does not belong to this host")
    if service.user_id != uid:
        raise OriginRefused("session belongs to another user")
    cache_key = f"jl-member:{service.service_id}:{uid}"
    if cache.get(cache_key) is None:
        if not has_project_access(service.user, service.project):
            raise OriginRefused("no longer a member of the project")
        cache.set(cache_key, 1, MEMBERSHIP_TTL)
    path, token = config.get("socket_path"), config.get("token")
    if not isinstance(path, str) or not isinstance(token, str):
        raise OriginRefused("session has no upstream")
    return SessionTarget(str(service.service_id), path, token)


def now() -> float:
    return time.time()
