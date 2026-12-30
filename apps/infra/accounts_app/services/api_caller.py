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
  session. A key that is right but paused or expired is told so: only who
  holds the key can present it, and a mistyped one looks the same otherwise.
* ``Authorization: Bearer <OAuth access token>`` — a remote MCP connector
  that signed the person in through ``/oauth/`` (``api_oauth``): the v1
  scopes granted at consent, the same project rights as a key.
* a logged-in browser session — every scope; the user's PROJECT rights still
  come from ``project_access`` and the SDK enforces CSRF on its writes.
* anything else — ``None``: 401, or the anonymous ``public`` class for an
  operation the public tier enables (the SDK decides that, not this hook).

``tier`` is the caller's priority class (API contract §12.2, API-Q001):
``paid`` while the account holds purchased prepaid credit, else ``member``.
It is decided here from the account, never from the request.
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone
from scitex_sdk.app.api_exec import ApiCaller

from .api_scopes import effective_scopes

#: ``last_used_at`` is written at most this often per key, so a busy script
#: does not turn every read into a row update.
LAST_USED_RESOLUTION = timedelta(minutes=1)

#: Every personal API key starts with this (``APIKey.generate_key``); any
#: other bearer is tried as an OAuth access token first.
KEY_PREFIX = "scitex_"


def _touch(key) -> None:
    now = timezone.now()
    if key.last_used_at is None or now - key.last_used_at >= LAST_USED_RESOLUTION:
        type(key).objects.filter(pk=key.pk).update(last_used_at=now)


def _tier(user) -> str:
    from apps.infra.spend_app.credits.ledger import has_paid_credit

    return "paid" if has_paid_credit(user) else "member"


def _refuse_known_key(reason) -> None:
    """401 with its own code for a key that exists and is paused or expired."""
    from django.urls import reverse
    from scitex_sdk.app.api_exec import ApiProblem

    from apps.infra.accounts_app.auth import KEY_EXPIRED, KEY_REVOKED
    from apps.infra.hub_api._common import full_address

    page = full_address(reverse("accounts_app:api_keys"))
    code, detail = {
        KEY_REVOKED: ("api.key_paused", f"this key is paused; activate it at {page}"),
        KEY_EXPIRED: ("api.key_expired", f"this key has expired; make one at {page}"),
    }.get(reason, (None, None))
    if code is not None:
        raise ApiProblem(
            401, code, detail, headers={"WWW-Authenticate": 'Bearer realm="scitex"'}
        )


def _refuse_hidden_app_api(request, user) -> None:
    """404 problem when the API belongs to an app hidden from ``user``.

    Per-app visibility (apps_app.services.app_audience): a restricted app's
    API answers exactly like a missing one, whoever is calling.
    """
    from scitex_sdk.app.api_exec import ApiProblem

    from apps.workspace.apps_app.services.app_audience import restricted_api_owner

    if restricted_api_owner(request.path, user) is not None:
        raise ApiProblem(404, "api.not_found", "no such API")


def api_caller(request):
    from apps.client_ip import get_client_ip
    from apps.infra.accounts_app.auth import is_bearer_throttled, resolve_api_key

    header = request.headers.get("Authorization", "")
    if header.startswith("Bearer "):
        raw = header[7:].strip()
        if (
            raw
            and not raw.startswith(KEY_PREFIX)
            and not is_bearer_throttled(get_client_ip(request))
        ):
            # An OAuth access token of a remote connector (api_oauth); one
            # that does not resolve falls through to the key lookup below,
            # which refuses it and counts the failure against the address.
            # An address already throttled for failing bearers is not looked
            # up at all (the key lookup refuses it the same way).
            from .api_oauth import oauth_caller

            caller = oauth_caller(request, _tier)
            if caller is not None:
                _refuse_hidden_app_api(request, caller.user)
                return caller
        key, reason = resolve_api_key(raw, get_client_ip(request))
        if key is None:
            _refuse_known_key(reason)
            return None
        _refuse_hidden_app_api(request, key.user)
        _touch(key)
        request.user = key.user
        return ApiCaller(
            user=key.user,
            scopes=effective_scopes(key.scopes, key.user),
            via="token",
            token_id=key.key_prefix,
            tier=_tier(key.user),
        )
    user = getattr(request, "user", None)
    _refuse_hidden_app_api(request, user)
    if getattr(user, "is_authenticated", False):
        return ApiCaller(user=user, scopes=("*",), via="session", tier=_tier(user))
    return None
