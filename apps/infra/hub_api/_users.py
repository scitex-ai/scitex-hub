"""``hub/users``: accounts over /api/v1/hub/users (rows #3, #39).

* ``GET /api/v1/hub/users/me`` — the caller, with the credential it used
  (``me`` is an alias for the caller's own id);
* ``GET /api/v1/hub/users/{user_id}`` — another account's public card;
* ``GET /api/v1/hub/users?q=`` — find accounts by username (collaborator
  lookup), public card fields only.

``id`` is ``UserProfile.public_id``, an opaque UUID, never ``User.pk``. Email
addresses are returned only to their owner.
"""

from __future__ import annotations

import uuid

from django.contrib.auth.models import User
from scitex_sdk.app.api_exec import ApiPage, ApiProblem
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiError, ApiField

from apps.infra.accounts_app.models import APIKey, UserProfile

from ._common import not_found, rfc3339, user_of

_H = __name__
MIN_QUERY_LENGTH = 2

OPERATIONS = (
    ApiOperation(
        "hub",
        "users",
        "list",
        f"{_H}:list_users",
        summary="Find accounts by username (public card fields)",
        params=(ApiField("q", "string", True, "Username fragment, 2+ characters"),),
        paginated=True,
        default_limit=10,
        max_limit=50,
        errors=(ApiError("hub.query_too_short", 400, "q needs 2 or more characters"),),
        rate_class="search",
    ),
    ApiOperation(
        "hub",
        "users",
        "get",
        f"{_H}:get_user",
        summary="An account; user_id 'me' is the caller with its credential",
    ),
)


def _public_id(user) -> str:
    profile, _created = UserProfile.objects.get_or_create(user=user)
    return str(profile.public_id)


def card(user) -> dict:
    return {
        "id": _public_id(user),
        "username": user.username,
        "full_name": user.get_full_name() or user.username,
    }


def _active_plan_id(user):
    from apps.infra.accounts_app.views.me_whoami_views import _active_plan_id as plan

    return plan(user)


def _me(call) -> dict:
    user = user_of(call)
    caller = call.caller
    credential = {"via": caller.via, "scopes": list(caller.scopes)}
    if caller.via == "token":
        key = APIKey.objects.filter(key_prefix=caller.token_id).first()
        credential.update(
            token_id=caller.token_id,
            expires_at=rfc3339(key.expires_at) if key else None,
        )
    return {
        **card(user),
        "email": user.email or None,
        "plan": _active_plan_id(user),
        "is_staff": bool(user.is_staff),
        "created_at": rfc3339(user.date_joined),
        "credential": credential,
    }


def get_user(call) -> dict:
    if call.id == "me":
        return _me(call)
    try:
        public_id = uuid.UUID(call.id)
    except ValueError:
        raise not_found() from None
    profile = (
        UserProfile.objects.select_related("user")
        .filter(public_id=public_id, user__is_active=True)
        .first()
    )
    if profile is None:
        raise not_found()
    if profile.user_id == user_of(call).pk:
        return _me(call)
    return card(profile.user)


def list_users(call) -> ApiPage:
    query = call.params["q"].strip()
    if len(query) < MIN_QUERY_LENGTH:
        raise ApiProblem(
            400,
            "hub.query_too_short",
            f"q needs {MIN_QUERY_LENGTH} or more characters",
            errors=[{"field": "q", "code": "too_short", "message": "2+ characters"}],
        )
    rows = User.objects.filter(is_active=True, username__icontains=query).order_by(
        "username"
    )
    page = list(rows[call.offset : call.offset + call.limit + 1])
    has_more = len(page) > call.limit
    return ApiPage([card(u) for u in page[: call.limit]], has_more=has_more)
