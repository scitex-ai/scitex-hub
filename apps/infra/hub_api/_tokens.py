"""``hub/tokens``: personal API tokens over /api/v1/hub/tokens (rows #4-#7).

A program manages its own keys without a browser:

* ``GET  /api/v1/hub/tokens``                    list the caller's tokens
* ``GET  /api/v1/hub/tokens/{token_id}``         one token
* ``POST /api/v1/hub/tokens``                    mint a token (201 + Location)
* ``DELETE /api/v1/hub/tokens/{token_id}``       revoke (204)
* ``POST /api/v1/hub/tokens/{token_id}/rotate``  new secret, same grant

The token id is the key's public prefix (``scitex_…`` first 16 characters),
never the database row id. The secret (``token``) appears exactly once, in the
answer that created it.

A token can mint or rotate only tokens it could act as itself: each requested
scope must be covered by the caller's own grant (a session holds ``*``). A
``hub:tokens:write`` token therefore cannot escalate to full access.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone
from scitex_sdk.app.api_exec import ApiPage, ApiProblem
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiError, ApiField

from apps.infra.accounts_app.models.api_key import APIKey, APIKeyLimitReached
from apps.infra.accounts_app.services.api_scopes import (
    DEFAULT_SCOPES,
    covers,
    effective_scopes,
    is_v1_scope,
)

from ._common import not_found, parse_rfc3339, rfc3339, user_of

_H = __name__
#: The answer field carrying the one-time secret. The SDK keeps it out of
#: the stored idempotent replay (``secret_fields``, scitex-sdk >= 0.5.2).
SECRET_FIELDS = ("token",)

_SCOPE_ERRORS = (
    ApiError("hub.invalid_scope", 400, "A scope is not in the v1 scope grammar"),
    ApiError("hub.scope_not_granted", 403, "A requested scope exceeds the caller's"),
)

OPERATIONS = (
    ApiOperation(
        "hub",
        "tokens",
        "list",
        f"{_H}:list_tokens",
        summary="The caller's API tokens (secrets are never listed)",
        paginated=True,
        default_limit=50,
        max_limit=200,
    ),
    ApiOperation(
        "hub", "tokens", "get", f"{_H}:get_token", summary="One of the caller's tokens"
    ),
    ApiOperation(
        "hub",
        "tokens",
        "create",
        f"{_H}:create_token",
        summary="Mint a token; the secret is returned once, in this answer",
        params=(
            ApiField("name", "string", True, "What the token is for"),
            ApiField("scopes", "array", False, "v1 scopes; default ['*:read']"),
            ApiField(
                "expires_at", "string", False, "RFC 3339 expiry; none = no expiry"
            ),
        ),
        errors=_SCOPE_ERRORS
        + (
            ApiError("hub.invalid_expiry", 400, "expires_at is not in the future"),
            ApiError(
                "hub.token_limit", 409, "The caller holds max_api_keys live tokens"
            ),
        ),
        secret_fields=SECRET_FIELDS,
    ),
    ApiOperation(
        "hub",
        "tokens",
        "delete",
        f"{_H}:revoke_token",
        summary="Revoke a token (it stops working at once)",
    ),
    ApiOperation(
        "hub",
        "tokens",
        "rotate",
        f"{_H}:rotate_token",
        item=True,
        summary="Replace a token's secret; the old secret stops working",
        errors=_SCOPE_ERRORS,
        secret_fields=SECRET_FIELDS,
    ),
)


def serialize(key: APIKey, secret: str | None = None) -> dict:
    if not key.is_active:
        status = "revoked"
    elif key.expires_at and key.expires_at <= timezone.now():
        status = "expired"
    else:
        status = "active"
    data = {
        "id": key.key_prefix,
        "name": key.name,
        "scopes": list(key.scopes or []),
        "status": status,
        "created_at": rfc3339(key.created_at),
        "last_used_at": rfc3339(key.last_used_at),
        "expires_at": rfc3339(key.expires_at),
    }
    if secret is not None:
        data["token"] = secret
    return data


def _owned(call) -> APIKey:
    key = APIKey.objects.filter(user=user_of(call), key_prefix=call.id).first()
    if key is None:
        raise not_found()
    return key


def _checked_scopes(call, requested) -> list:
    scopes = list(requested) if requested else list(DEFAULT_SCOPES)
    bad = [s for s in scopes if not isinstance(s, str) or not is_v1_scope(s)]
    if bad:
        raise ApiProblem(
            400,
            "hub.invalid_scope",
            f"not v1 scopes: {', '.join(map(str, bad))} "
            "(use <package>:<resource>:<read|write> or a wildcard such as *:read)",
            errors=[
                {"field": "scopes", "code": "invalid", "message": str(s)} for s in bad
            ],
        )
    beyond = [s for s in scopes if not covers(call.caller.scopes, s)]
    if beyond:
        raise ApiProblem(
            403,
            "hub.scope_not_granted",
            f"this credential cannot grant: {', '.join(beyond)}",
            errors=[
                {"field": "scopes", "code": "not_granted", "message": s} for s in beyond
            ],
        )
    return list(dict.fromkeys(scopes))


def list_tokens(call) -> ApiPage:
    rows = APIKey.objects.filter(user=user_of(call)).order_by("-created_at", "-pk")
    total = rows.count()
    page = list(rows[call.offset : call.offset + call.limit])
    return ApiPage(
        [serialize(k) for k in page],
        has_more=call.offset + len(page) < total,
        total=total,
    )


def get_token(call) -> dict:
    return serialize(_owned(call))


def _refuse_delegated_caller(call) -> None:
    """An OAuth-delegated caller (a third-party app) never mints API keys.

    A key outlives the consent the person gave the app and is revoked
    separately, so minting or rotating one needs the person's own key or
    session.
    """
    if getattr(call.caller, "via", None) == "oauth":
        raise ApiProblem(
            403,
            "api.forbidden",
            "API keys are created with your own key or in the browser",
        )


def create_token(call) -> dict:
    _refuse_delegated_caller(call)
    name = call.params["name"].strip()[:100]
    if not name:
        raise ApiProblem(400, "api.invalid_parameter", "name must not be blank")
    scopes = _checked_scopes(call, call.params.get("scopes"))
    expires_at = None
    if call.params.get("expires_at"):
        expires_at = parse_rfc3339(call.params["expires_at"], "expires_at")
        if expires_at <= timezone.now():
            raise ApiProblem(
                400, "hub.invalid_expiry", "expires_at must be in the future"
            )
    try:
        key, secret = APIKey.create_key(
            user=user_of(call), name=name, scopes=scopes, expires_at=expires_at
        )
    except APIKeyLimitReached:
        raise ApiProblem(
            409, "hub.token_limit", APIKey.limit_message(user_of(call))
        ) from None
    return serialize(key, secret)


def revoke_token(call) -> None:
    key = _owned(call)
    if key.is_active:
        key.is_active = False
        key.save(update_fields=["is_active"])
    return None


def rotate_token(call) -> dict:
    _refuse_delegated_caller(call)
    old = _owned(call)
    if not old.is_active:
        raise not_found()
    # The caller must hold everything the token grants on v1, or rotation
    # would hand a narrower token a secret for a broader one. The stored
    # names are kept verbatim: legacy surfaces (``/mcp``) still read them.
    # A legacy name (``mcp``, ``api``, ``publish``) also grants things on the
    # legacy surfaces that its v1 meaning does not capture, so its secret is
    # handed only to a caller with full access.
    if all(is_v1_scope(str(s)) for s in old.scopes or []):
        granted = effective_scopes(old.scopes, old.user)
    else:
        granted = ("*",)
    beyond = [s for s in granted if not covers(call.caller.scopes, s)]
    if beyond:
        raise ApiProblem(
            403,
            "hub.scope_not_granted",
            f"this credential cannot grant: {', '.join(beyond)}",
        )
    scopes = list(old.scopes or [])
    with transaction.atomic():
        old.is_active = False
        old.save(update_fields=["is_active"])
        key, secret = APIKey.create_key(
            user=old.user, name=old.name, scopes=scopes, expires_at=old.expires_at
        )
    return serialize(key, secret)
