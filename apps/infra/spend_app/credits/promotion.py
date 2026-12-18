"""The SciTeX promotion account: free/public usage SciTeX pays for.

Operator direction 2026-11-29: free public light computation is booked
internally as promotion against a monthly budget (USD 40, operator to confirm),
in SHADOW mode until confirmed. Promotion rows never touch a user's balance;
they are recorded on the promotion account (amount in ``rated_usd``) so the
ledger is the one place the spend is measured.

When a booking crosses 50 / 80 / 100 % of the budget, ONE alert per (month,
kind, threshold) is recorded (``PromotionAlert``) and mailed to the ops list
(``settings.ADMINS``, dev@). When the budget is spent, free calls are DEGRADED
to a lower priority by the admission hook, never refused; in shadow mode
:func:`promotion_enforced` is False and the hook only logs.

:func:`promotion_budget_exhausted` is on the per-call admission path, so its
answer is cached for :data:`EXHAUSTED_CACHE_SECONDS` and refreshed at once
whenever a booking crosses a threshold.
"""

from __future__ import annotations

import logging
from decimal import Decimal

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from ..credit_models import CreditEntry, PromotionAlert
from . import config, ledger

logger = logging.getLogger("scitex")

EXHAUSTED_CACHE_SECONDS = 60


def _cache_key(kind: str, period: str) -> str:
    return f"spend:credits:promotion-exhausted:{kind}:{period}"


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


def budget_for(kind: str) -> Decimal:
    """The monthly budget of one usage kind.

    The anonymous compile pool has its own ceiling (a hard stop, see
    ``spend_app.services.anon_compile``), so the "no signup" demo can never
    eat the light public tier's budget; every other kind shares the
    promotion budget.
    """
    from apps.infra.spend_app.services import anon_compile

    if kind == anon_compile.USAGE_KIND:
        return anon_compile.monthly_ceiling_usd()
    return promotion_budget_usd()


def promotion_enforced() -> bool:
    return config.promotion_mode() == "enforce"


def _percent(spend: Decimal, budget: Decimal) -> int:
    return 100 if budget <= 0 else int(spend * 100 / budget)


def promotion_budget_exhausted(
    kind: str = "public_compute", period: str | None = None
) -> bool:
    period = period or ledger.current_period()
    key = _cache_key(kind, period)
    cached = cache.get(key)
    if cached is None:
        budget = budget_for(kind)
        cached = budget <= 0 or promotion_spend_usd(kind, period) >= budget
        cache.set(key, cached, EXHAUSTED_CACHE_SECONDS)
    return bool(cached)


def _alert(
    kind: str, period: str, threshold: int, spend: Decimal, budget: Decimal
) -> None:
    try:
        with transaction.atomic():
            alert = PromotionAlert.objects.create(
                period=period,
                usage_kind=kind,
                threshold=threshold,
                spend_usd=spend,
                budget_usd=budget,
                mode=config.promotion_mode(),
            )
    except IntegrityError:  # already alerted for this month and threshold
        return
    from django.core.mail import mail_admins

    subject = f"Promotion budget {threshold}% used ({kind}, {period})"
    body = (
        f"Sponsored {kind} usage this month: ${spend} of the ${budget} promotion budget "
        f"({threshold}% threshold). Mode: {alert.mode} "
        f"({'free calls are now degraded to lower priority' if alert.mode == 'enforce' and threshold >= 100 else 'record only, nothing degraded'})."
    )
    try:
        mail_admins(subject, body, fail_silently=False)
        PromotionAlert.objects.filter(pk=alert.pk).update(emailed_at=timezone.now())
    except Exception as exc:  # noqa: BLE001 - recorded on the row and logged, never lost
        logger.exception("promotion budget alert mail failed")
        PromotionAlert.objects.filter(pk=alert.pk).update(
            email_error=f"{type(exc).__name__}: {exc}"
        )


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
    period = ledger.current_period()
    before = promotion_spend_usd(usage_kind, period)
    entry, created = ledger.append(
        ledger.promotion_account(),
        kind=CreditEntry.Kind.PROMOTION,
        idempotency_key=idempotency_key,
        rated=Decimal(amount_usd),
        period=period,
        token_id=token_id,
        operation_id=operation_id,
        usage_kind=usage_kind,
        request_id=request_id,
        detail={**(detail or {}), **({"user_id": user_id} if user_id else {})},
    )
    if created:
        budget = budget_for(usage_kind)
        after = before + entry.rated_usd
        crossed = [
            t
            for t in PromotionAlert.THRESHOLDS
            if _percent(before, budget) < t <= _percent(after, budget)
        ]
        for threshold in crossed:
            _alert(usage_kind, period, threshold, after, budget)
        if crossed:
            cache.delete(_cache_key(usage_kind, period))
    return entry, created


__all__ = [
    "EXHAUSTED_CACHE_SECONDS",
    "budget_for",
    "promotion_budget_exhausted",
    "promotion_budget_usd",
    "promotion_enforced",
    "promotion_spend_usd",
    "record_promotion_usage",
]
