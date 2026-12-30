"""``hub/credits``: an API caller reads its own bill (balance, usage, spend, prices).

* ``GET /api/v1/hub/credits/me``      the caller's plan, balance and this month's use
* ``GET /api/v1/hub/credit-entries``  the caller's ledger rows (usage, grants,
  purchases), newest first, filterable by key, operation, kind and period
* ``GET /api/v1/hub/usage-totals``    spend per API key and/or per operation
* ``GET /api/v1/hub/prices``          the price list the meter charges (public)

Everything is read from the existing single sources: the credit ledger
(``spend_app.credits.ledger``), the plans (``settings.CLOUD_PLAN`` through
``public_app.plan_facts``), the packs and per-call fees (``settings.CREDITS``)
and the catalog rate card (``pricing.json`` through ``spend_app.services.catalog``).
Nothing here restates a price.

A caller only ever sees its own account's rows. Buying credit stays a human
step on the web Billing page (``billing_url``); ``purchase_available`` says
whether that page can take a payment on this host.

These reads are not booked by the meter (``credits.meter.UNBOOKED_OPERATIONS``):
reading the bill costs nothing and adds no rows to it.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from django.urls import reverse
from scitex_sdk.app.api_exec import ApiPage, ApiProblem
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiError, ApiField

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.spend_app.credit_models import CreditEntry

from ._common import not_found, parse_rfc3339, rfc3339, user_of

_H = __name__
CURRENCY = "USD"
MICRO = Decimal("0.000001")
_PERIOD_FIELDS = (
    ApiField("since", "string", False, "RFC 3339 start (inclusive)"),
    ApiField("until", "string", False, "RFC 3339 end (exclusive)"),
)

OPERATIONS = (
    ApiOperation(
        "hub",
        "credits",
        "get",
        f"{_H}:get_credits",
        summary="The caller's plan, credit balance (free grant and paid) and this month's use; credit_id is 'me'",
    ),
    ApiOperation(
        "hub",
        "credit-entries",
        "list",
        f"{_H}:list_credit_entries",
        summary="The caller's ledger rows, newest first (kind=debit for metered usage)",
        params=(
            ApiField(
                "kind",
                "string",
                False,
                "Only this kind of row",
                enum=tuple(CreditEntry.Kind.values),
            ),
            ApiField("token", "string", False, "Only rows of this API key id"),
            ApiField("operation_id", "string", False, "Only rows of this operation"),
            *_PERIOD_FIELDS,
        ),
        paginated=True,
        default_limit=50,
        max_limit=200,
    ),
    ApiOperation(
        "hub",
        "usage-totals",
        "list",
        f"{_H}:list_usage_totals",
        summary="What the caller spent per API key and/or per operation over a period (default: this month)",
        params=(
            ApiField(
                "group_by",
                "string",
                False,
                "token (default), operation, or token_operation",
                enum=("token", "operation", "token_operation"),
            ),
            *_PERIOD_FIELDS,
        ),
        errors=(ApiError("hub.invalid_grouping", 400, "group_by is not supported"),),
        paginated=True,
        default_limit=50,
        max_limit=200,
    ),
    ApiOperation(
        "hub",
        "prices",
        "list",
        f"{_H}:list_prices",
        summary="The price list: plans, credit packs, per-call fees and metered rates",
        paginated=True,
        default_limit=100,
        max_limit=200,
        public=True,
    ),
)


def usd(value) -> str | None:
    """An amount as a fixed six-decimal USD string (the ledger's precision)."""
    if value is None:
        return None
    return str(Decimal(value).quantize(MICRO))


def _month_bounds(now: datetime | None = None) -> tuple[datetime, datetime]:
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1)
    else:
        end = start.replace(month=start.month + 1)
    return start, end


def _period(call, *, default_month: bool) -> tuple[datetime | None, datetime | None]:
    since = call.params.get("since")
    until = call.params.get("until")
    since = parse_rfc3339(since, "since") if since else None
    until = parse_rfc3339(until, "until") if until else None
    if since is None and until is None and default_month:
        since = _month_bounds()[0]
    return since, until


# ------------------------------------------------------------------ balance
def _plan(user) -> dict:
    from apps.infra.accounts_app.views.me_whoami_views import _active_plan_id
    from apps.infra.public_app.plan_facts import plan_facts

    plan_id = _active_plan_id(user)
    plan = next((p for p in plan_facts(user).plans if p.id == plan_id), None)
    return {
        "id": plan_id,
        "name": plan.name if plan else None,
        # "prepaid": usage beyond the included credit is paid from credit
        # packs and stops at zero; "metered": it is billed at the rate card.
        "overage": plan.overage if plan else None,
        "included_credit_usd": (usd(plan.included_credit_usd) if plan else None),
    }


def get_credits(call) -> dict:
    if call.id != "me":
        raise not_found()
    from apps.infra.spend_app.credits import config, free_cap, grants, ledger

    user = user_of(call)
    # The same lazy monthly grant the credit gate applies before a call.
    grants.ensure_monthly_grant(user)
    balance = ledger.balance(user)
    start, end = _month_bounds()
    used = ledger.usage_totals(user, group_by="token", since=start, until=end)
    rated = sum((r["rated_usd"] for r in used), Decimal("0"))
    from_grant = sum((r["from_grant_usd"] for r in used), Decimal("0"))
    from_paid = sum((r["from_paid_usd"] for r in used), Decimal("0"))
    request = call.request
    billing = reverse("accounts_app:billing")
    return {
        "id": "me",
        "currency": CURRENCY,
        "plan": _plan(user),
        "grant_usd": usd(balance.grant_usd),
        "paid_usd": usd(balance.paid_usd),
        "total_usd": usd(balance.total_usd),
        "period": {
            "start": rfc3339(start),
            "end": rfc3339(end),
            "calls": sum(r["calls"] for r in used),
            "rated_usd": usd(rated),
            "from_grant_usd": usd(from_grant),
            "from_paid_usd": usd(from_paid),
            # Usage admitted while the balance was positive that cost more
            # than was left (never taken below zero).
            "overage_usd": usd(rated - from_grant - from_paid),
        },
        # The host-wide monthly cap on free usage (no other account's data):
        # while reached, free calls are refused until resets_at.
        "free_usage": {
            "cap_reached": free_cap.free_cap_reached(),
            "resets_at": free_cap.resets_at_text(),
        },
        # The monthly cap on usage beyond the included credit
        # (hub.spend-caps.get / update for details and to change it).
        "spend_cap": _spend_cap(user),
        "free_grant_requires_verified_email": True,
        "email_verified": grants.is_email_verified(user),
        "purchase_available": config.purchases_enabled(),
        "billing_url": request.build_absolute_uri(billing) if request else billing,
    }


def _spend_cap(user) -> dict:
    from ._spend_caps import serialize

    cap = serialize(user)
    keys = (
        "monthly_cap_usd",
        "max_cap_usd",
        "overage_usd",
        "cap_reached",
        "overage_metered",
    )
    return {k: cap[k] for k in keys}


# ------------------------------------------------------------------ entries
def _outcome(entry: CreditEntry, status) -> str | None:
    if entry.kind != CreditEntry.Kind.DEBIT or status is None:
        return None
    try:
        return "succeeded" if 200 <= int(status) < 300 else "failed"
    except (TypeError, ValueError):
        return None


def serialize_entry(entry: CreditEntry) -> dict:
    detail = entry.detail or {}
    status = detail.get("status")
    return {
        "id": entry.row_hash,
        "created_at": rfc3339(entry.created_at),
        "kind": entry.kind,
        "operation_id": entry.operation_id or None,
        "token_id": entry.token_id or None,
        "request_id": entry.request_id or None,
        "status": status,
        "outcome": _outcome(entry, status),
        "rated_usd": usd(entry.rated_usd),
        "grant_delta_usd": usd(entry.grant_delta_usd),
        "paid_delta_usd": usd(entry.paid_delta_usd),
        "grant_balance_after_usd": usd(entry.grant_balance_after_usd),
        "paid_balance_after_usd": usd(entry.paid_balance_after_usd),
    }


def list_credit_entries(call) -> ApiPage:
    from apps.infra.spend_app.credits import ledger

    since, until = _period(call, default_month=False)
    rows = ledger.entries(
        user_of(call),
        kind=call.params.get("kind") or None,
        token_id=call.params.get("token") or None,
        operation_id=call.params.get("operation_id") or None,
        since=since,
        until=until,
    )
    total = rows.count()
    page = list(rows[call.offset : call.offset + call.limit])
    return ApiPage(
        [serialize_entry(e) for e in page],
        has_more=call.offset + len(page) < total,
        total=total,
    )


# ------------------------------------------------------------- usage totals
def list_usage_totals(call) -> ApiPage:
    from apps.infra.spend_app.credits import ledger

    group_by = call.params.get("group_by") or "token"
    if group_by not in ledger.USAGE_GROUPS:
        raise ApiProblem(
            400,
            "hub.invalid_grouping",
            f"group_by must be one of {', '.join(ledger.USAGE_GROUPS)}",
        )
    user = user_of(call)
    since, until = _period(call, default_month=True)
    rows = ledger.usage_totals(user, group_by=group_by, since=since, until=until)
    names = dict(APIKey.objects.filter(user=user).values_list("key_prefix", "name"))
    out = []
    for row in rows:
        item = {}
        if "token_id" in row:
            item["token_id"] = row["token_id"] or None
            item["token_name"] = names.get(row["token_id"]) if row["token_id"] else None
        if "operation_id" in row:
            item["operation_id"] = row["operation_id"] or None
        item.update(
            {
                "calls": row["calls"],
                "rated_usd": usd(row["rated_usd"]),
                "from_grant_usd": usd(row["from_grant_usd"]),
                "from_paid_usd": usd(row["from_paid_usd"]),
                "currency": CURRENCY,
                "since": rfc3339(since),
                "until": rfc3339(until),
            }
        )
        out.append(item)
    page = out[call.offset : call.offset + call.limit]
    return ApiPage(page, has_more=call.offset + len(page) < len(out), total=len(out))


# ------------------------------------------------------------------- prices
def _price(row_id, kind, unit, amount, description, **extra) -> dict:
    return {
        "id": row_id,
        "kind": kind,
        "unit": unit,
        # None = to be announced.
        "amount_usd": usd(amount),
        "currency": CURRENCY,
        "operation_id": extra.pop("operation_id", None),
        "credit_usd": usd(extra.pop("credit_usd", None)),
        "description": description,
        **extra,
    }


def price_rows() -> list[dict]:
    """Every price an account can be charged, from the sources the meter reads."""
    from apps.infra.public_app.plan_facts import plan_facts
    from apps.infra.spend_app.credits import config
    from apps.infra.spend_app.services.catalog import rates

    facts = plan_facts()
    card = rates()
    rows = [
        _price(
            f"plan.{plan.id}",
            "plan",
            "month",
            plan.price_usd_month,
            "Plan price; credit_usd is the usage credit included each month",
            credit_usd=plan.included_credit_usd,
            # The plan's name, from settings.CLOUD_PLAN (the only place it is set).
            name=plan.name,
            overage=plan.overage,
            trial_days=plan.trial_days,
        )
        for plan in facts.plans
    ]
    rows += [
        _price(
            f"credit-pack.{pack.id}",
            "credit_pack",
            "pack",
            pack.price_usd,
            "Prepaid credit, bought on the web Billing page; it does not expire",
            credit_usd=pack.credit_usd,
        )
        for pack in facts.packs
    ]
    rows += [
        _price(
            f"operation-fee.{operation_id}",
            "operation_fee",
            "call",
            fee,
            "Per successful call; a refused or failed call costs nothing",
            operation_id=operation_id,
        )
        for operation_id, fee in sorted(config.operation_fees().items())
    ]
    rows += [
        _price(
            "compute.cpu-unit-hour",
            "compute",
            "cpu_unit_hour",
            card.cpu_unit_hour_usd,
            "CPU time of a call (wall time when CPU time was not sampled)",
        ),
        _price(
            "egress.gb",
            "egress",
            "gb",
            card.egress_gb_usd,
            "Bytes a call returns",
        ),
    ]
    return rows


def list_prices(call) -> ApiPage:
    rows = price_rows()
    page = rows[call.offset : call.offset + call.limit]
    return ApiPage(page, has_more=call.offset + len(page) < len(rows), total=len(rows))
