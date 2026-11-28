"""The SciTeX promotion account: free/public usage SciTeX pays for.

Operator direction 2026-11-29: free public light computation is booked
internally as promotion against a monthly budget (USD 40, operator to confirm),
in SHADOW mode until confirmed. Promotion rows never touch a user's balance;
they are recorded on the promotion account with ``bucket = none`` (amount in
``rated_usd``) so the ledger is the one place the spend is measured.

When the budget is spent, free calls are DEGRADED to a lower priority by the
admission hook (never refused). In shadow mode :func:`promotion_budget_exhausted`
still reports the truth; the caller decides from :func:`promotion_enforced`.
"""

from __future__ import annotations

from decimal import Decimal

from django.db.models import Sum

from ..credit_models import CreditEntry
from . import config, ledger


def record_promotion_usage(
    amount_usd,
    *,
    idempotency_key,
    usage_kind="public_compute",
    token_id="",
    operation_id="",
    request_id="",
    user_id=None,
    detail=None,
):
    """Book sponsored usage. Returns ``(entry, created)``; never changes a balance."""
    return ledger.append(
        ledger.promotion_account(),
        kind=CreditEntry.Kind.PROMOTION,
        idempotency_key=idempotency_key,
        rated=Decimal(amount_usd),
        token_id=token_id,
        operation_id=operation_id,
        usage_kind=usage_kind,
        request_id=request_id,
        detail={**(detail or {}), **({"user_id": user_id} if user_id else {})},
    )


def promotion_spend_usd(
    kind: str = "public_compute", period: str | None = None
) -> Decimal:
    total = CreditEntry.objects.filter(
        account__kind="promotion",
        kind=CreditEntry.Kind.PROMOTION,
        usage_kind=kind,
        period=period or ledger.current_period(),
    ).aggregate(total=Sum("rated_usd"))["total"]
    return total or Decimal("0")


def promotion_budget_usd() -> Decimal:
    return config.promotion_budget_usd()


def promotion_budget_exhausted(
    kind: str = "public_compute", period: str | None = None
) -> bool:
    budget = promotion_budget_usd()
    return budget <= 0 or promotion_spend_usd(kind, period) >= budget


def promotion_enforced() -> bool:
    return config.promotion_mode() == "enforce"


__all__ = [
    "promotion_budget_exhausted",
    "promotion_budget_usd",
    "promotion_enforced",
    "promotion_spend_usd",
    "record_promotion_usage",
]
