"""``hub/push-subscriptions``: the caller's devices that get notifications.

* ``GET    /api/v1/hub/push-subscriptions``            the caller's devices
* ``POST   /api/v1/hub/push-subscriptions``            add this device
* ``DELETE /api/v1/hub/push-subscriptions/{id}``       remove a device
* ``POST   /api/v1/hub/push-subscriptions/{id}/test``  send it a test

The values of a new device are what the browser's ``pushManager.subscribe()``
gives. Its endpoint must be an address of a known push service
(``push_app.services.endpoints``) and is never shown again: a page recognises
its own device by ``fingerprint``, the SHA-256 of the endpoint.
"""

from __future__ import annotations

from uuid import UUID

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _
from scitex_sdk.app.api_exec import ApiPage, ApiProblem
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiError, ApiField

from ._common import not_found, rfc3339, user_of

_H = __name__
MAX_DEVICES = 20
TEST_TTL_SECONDS = 5 * 60

_OFF = ApiError("hub.push_off", 503, "This site has no key for push services")

OPERATIONS = (
    ApiOperation(
        "hub",
        "push-subscriptions",
        "list",
        f"{_H}:list_devices",
        summary="The caller's devices that get notifications",
        paginated=True,
        default_limit=MAX_DEVICES,
        max_limit=MAX_DEVICES,
    ),
    ApiOperation(
        "hub",
        "push-subscriptions",
        "create",
        f"{_H}:add_device",
        summary="Send the caller's notifications to this browser's push subscription",
        params=(
            ApiField("endpoint", "string", True, "endpoint of the PushSubscription"),
            ApiField("p256dh", "string", True, "keys.p256dh of the PushSubscription"),
            ApiField("auth", "string", True, "keys.auth of the PushSubscription"),
            ApiField("label", "string", False, "A name for the device"),
        ),
        errors=(
            _OFF,
            ApiError("hub.push_endpoint", 400, "Not an address of a push service"),
            ApiError("hub.push_device_limit", 409, "Too many devices"),
        ),
    ),
    ApiOperation(
        "hub",
        "push-subscriptions",
        "delete",
        f"{_H}:remove_device",
        summary="Stop notifications to one of the caller's devices",
    ),
    ApiOperation(
        "hub",
        "push-subscriptions",
        "test",
        f"{_H}:test_device",
        item=True,
        summary="Send a test notification to one of the caller's devices",
        errors=(_OFF,),
    ),
)


def serialize(device) -> dict:
    return {
        "id": str(device.public_id),
        "label": device.label,
        "fingerprint": device.fingerprint,
        "created_at": rfc3339(device.created_at),
        "last_success_at": rfc3339(device.last_success_at),
    }


def _devices(call):
    from apps.infra.push_app.models import PushSubscription

    return PushSubscription.objects.filter(user=user_of(call))


def _owned(call):
    try:
        device = _devices(call).filter(public_id=UUID(str(call.id))).first()
    except ValueError:
        device = None
    if device is None:
        raise not_found()
    return device


def _require_push() -> None:
    from apps.infra.push_app.services import push_ready

    if not push_ready():
        raise ApiProblem(
            503, "hub.push_off", "notifications are not set up on this site"
        )


def list_devices(call) -> ApiPage:
    rows = _devices(call)
    total = rows.count()
    page = list(rows[call.offset : call.offset + call.limit])
    return ApiPage(
        [serialize(d) for d in page],
        has_more=call.offset + len(page) < total,
        total=total,
    )


def add_device(call) -> dict:
    from apps.infra.push_app.models import PushSubscription
    from apps.infra.push_app.services import endpoints

    _require_push()
    endpoint = call.params["endpoint"]
    if not endpoints.endpoint_allowed(endpoint):
        raise ApiProblem(
            400, "hub.push_endpoint", "endpoint is not an address of a push service"
        )
    for field, valid in (
        ("p256dh", endpoints.device_key_valid),
        ("auth", endpoints.auth_valid),
    ):
        if not valid(call.params[field]):
            raise ApiProblem(
                400,
                "api.invalid_parameter",
                f"{field} is not a key of a PushSubscription",
                errors=[{"field": field, "code": "invalid", "message": "not a key"}],
            )
    user = user_of(call)
    with transaction.atomic():
        # One request at a time per person, so the limit holds.
        get_user_model().objects.select_for_update().get(pk=user.pk)
        if _devices(call).exclude(endpoint=endpoint).count() >= MAX_DEVICES:
            raise ApiProblem(
                409, "hub.push_device_limit", f"at most {MAX_DEVICES} devices"
            )
        device, _created = PushSubscription.objects.update_or_create(
            endpoint=endpoint,
            defaults={
                "user": user,
                "p256dh": call.params["p256dh"],
                "auth": call.params["auth"],
                "label": (call.params.get("label") or "").strip()[:80],
                "language": get_language() or "",
            },
        )
    return serialize(device)


def remove_device(call) -> None:
    _owned(call).delete()
    return None


def test_device(call) -> dict:
    from apps.infra.push_app.services.notify import payload_for
    from apps.infra.push_app.tasks import send_push

    _require_push()
    device = _owned(call)
    payload = payload_for(
        device,
        title="SciTeX",
        body=_("Notifications work on this device."),
        url="/accounts/settings/profile/#notifications",
        tag="test",
    )
    send_push.delay(device.pk, payload, TEST_TTL_SECONDS)
    return serialize(device)
