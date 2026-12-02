"""The Hub's caller for leaf APIs served at /api/v1/ (``SCITEX_API_CALLER``).

scitex-sdk serves every admitted ``scitex.apis`` plugin generically
(``scitex_sdk.app.api_serve``) and asks the HOST who is calling and what the
credential grants. This is that answer, and it knows nothing about any leaf:

* ``Authorization: Bearer scitex_…`` — the Hub's personal API key. Its scopes
  are the key's own in the v1 grammar (``<package>:<resource>:<read|write>``,
  wildcards ``*``, ``*:read``, ``<package>:*:read``…); legacy scope names are
  mapped by :func:`~.api_scopes.effective_scopes` (API-A005). A presented key
  that does not resolve is refused outright (the SDK answers 401
  problem+json) — a bad bearer never falls back to anonymous or to the
  session.
* a logged-in browser session — every scope; the user's PROJECT rights still
  come from ``project_access`` and the SDK enforces CSRF on its writes.
* anything else — ``None`` (401).
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone
from scitex_sdk.app.api_exec import ApiCaller

from .api_scopes import effective_scopes

#: ``last_used_at`` is written at most this often per key, so a busy script
#: does not turn every read into a row update.
LAST_USED_RESOLUTION = timedelta(minutes=1)


def _touch(key) -> None:
    now = timezone.now()
    if key.last_used_at is None or now - key.last_used_at >= LAST_USED_RESOLUTION:
        type(key).objects.filter(pk=key.pk).update(last_used_at=now)


def api_caller(request):
    from apps.client_ip import get_client_ip
    from apps.infra.accounts_app.auth import resolve_api_key

    header = request.headers.get("Authorization", "")
    if header.startswith("Bearer "):
        key, _reason = resolve_api_key(header[7:].strip(), get_client_ip(request))
        if key is None:
            return None
        _touch(key)
        request.user = key.user
        return ApiCaller(
            user=key.user,
            scopes=effective_scopes(key.scopes, key.user),
            via="token",
            token_id=key.key_prefix,
        )
    user = getattr(request, "user", None)
    if getattr(user, "is_authenticated", False):
        return ApiCaller(user=user, scopes=("*",), via="session")
    return None
