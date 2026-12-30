"""``hub/spend-caps``: the caller's monthly spend cap over /api/v1/hub/spend-caps.

* ``GET   /api/v1/hub/spend-caps/me``  the cap, its bounds and this month's overage
* ``PATCH /api/v1/hub/spend-caps/me``  set it (``monthly_cap_usd``; null = plan default)

The cap is the most the holder lets the account spend beyond what is included
each month. On a plan whose overage is metered, API calls past the balance
are billed up to it and refused at it (402 ``host.spend_cap_reached``). The
web Spend controls page sets the same value
(``spend_app.services.spend_cap.set_monthly_cap``).
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from scitex_sdk.app.api_exec import ApiProblem
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiError, ApiField

from ._common import not_found, user_of

_H = __name__

OPERATIONS = (
    ApiOperation(
        "hub",
        "spend-caps",
        "get",
        f"{_H}:get_spend_cap",
        summary="The caller's monthly spend cap and this month's overage; spend_cap_id is 'me'",
    ),
    ApiOperation(
        "hub",
        "spend-caps",
        "update",
        f"{_H}:update_spend_cap",
        summary="Set the caller's monthly spend cap in USD (null = the plan default)",
        params=(
            ApiField(
                "monthly_cap_usd",
                "string",
                False,
                "USD amount from 0 to max_cap_usd; null or empty = the plan default",
            ),
        ),
        errors=(ApiError("hub.invalid_cap", 400, "The cap is not an amount in range"),),
    ),
)


def serialize(user) -> dict:
    from apps.infra.spend_app.credits import plan
    from apps.infra.spend_app.services import gate, spend_cap

    cap, is_default, terms = gate.effective_cap(user)
    overage, _cap = spend_cap.api_overage(user)
    return {
        "id": "me",
        "currency": "USD",
        "monthly_cap_usd": str(cap),
        "is_plan_default": is_default,
        "default_cap_usd": str(terms.default_cap_usd),
        "max_cap_usd": str(terms.max_cap_usd),
        # Metered API usage beyond the balance this month (UTC).
        "overage_usd": str(overage.quantize(Decimal("0.000001"))),
        # A prepaid plan stops at its balance; this cap stops nothing there.
        "cap_reached": spend_cap.cap_reached(user),
        # Whether usage past the balance is billed up to the cap ("metered"),
        # or the account stops at a zero balance (prepaid).
        "overage_metered": plan.overage_metered(user),
    }


def get_spend_cap(call) -> dict:
    if call.id != "me":
        raise not_found()
    return serialize(user_of(call))


def update_spend_cap(call) -> dict:
    if call.id != "me":
        raise not_found()
    from apps.infra.spend_app.services import spend_cap

    raw = call.params.get("monthly_cap_usd")
    raw = None if raw is None else str(raw).strip()
    try:
        value = None if not raw else Decimal(raw)
        spend_cap.set_monthly_cap(user_of(call), value)
    except (InvalidOperation, ValueError) as exc:
        raise ApiProblem(
            400,
            "hub.invalid_cap",
            str(exc) or "monthly_cap_usd must be an amount in USD",
            errors=[
                {"field": "monthly_cap_usd", "code": "invalid", "message": str(exc)}
            ],
        ) from None
    return serialize(user_of(call))
