"""The global monthly cap on ALL free usage SciTeX pays for.

Free usage is every amount SciTeX gives away in a month, summed from the
ledger (the one place spend is measured):

* the promotion account's rows (sponsored public-tier calls and the anonymous
  compile pool, every ``usage_kind``);
* what members' calls drew from the monthly free grant (the grant bucket of
  their debits; purchased credit is not free usage).

The per-kind budgets (:mod:`.promotion`: degrade, never refuse; the anonymous
pool's own ceiling) stay as they are. This cap is the backstop over their sum:
once the month's free usage reaches ``settings.CREDITS["free_usage_cap_usd"]``,
admission refuses calls that would add to it (429
``host.free_budget_exhausted``, retryable, ``Retry-After`` = the next UTC
month) while callers paying from purchased credit are unaffected.

:func:`free_cap_reached` is on the per-call admission path, so its answer is
cached for :data:`CACHE_SECONDS`.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from django.core.cache import cache
from django.db.models import Sum

from ..credit_models import CreditAccount, CreditEntry
from . import config, ledger

CODE = "host.free_budget_exhausted"
CACHE_SECONDS = 60


def _cache_key(period: str) -> str:
    return f"spend:credits:free-cap-reached:{period}"


def free_usage_usd(period: str | None = None) -> Decimal:
    """What SciTeX gave away this month: promotion rows + grant-bucket debits."""
    period = period or ledger.current_period()
    promoted = CreditEntry.objects.filter(
        account__kind=CreditAccount.Kind.PROMOTION,
        kind=CreditEntry.Kind.PROMOTION,
        period=period,
    ).aggregate(total=Sum("rated_usd"))["total"] or Decimal("0")
    granted = CreditEntry.objects.filter(
        account__kind=CreditAccount.Kind.USER,
        kind=CreditEntry.Kind.DEBIT,
        period=period,
    ).aggregate(total=Sum("grant_delta_usd"))["total"] or Decimal("0")
    return promoted - granted


def free_cap_reached(period: str | None = None) -> bool:
    period = period or ledger.current_period()
    key = _cache_key(period)
    cached = cache.get(key)
    if cached is None:
        cap = config.free_usage_cap_usd()
        cached = cap <= 0 or free_usage_usd(period) >= cap
        cache.set(key, cached, CACHE_SECONDS)
    return bool(cached)


def resets_at(now: datetime | None = None) -> datetime:
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start.month == 12:
        return start.replace(year=start.year + 1, month=1)
    return start.replace(month=start.month + 1)


def resets_at_text(now: datetime | None = None) -> str:
    """:func:`resets_at` as RFC 3339 UTC with ``Z``."""
    return resets_at(now).strftime("%Y-%m-%dT%H:%M:%SZ")


def seconds_to_reset() -> int:
    now = datetime.now(timezone.utc)
    return int((resets_at(now) - now).total_seconds()) + 1


def refusal_detail() -> str:
    return (
        "This month's free usage budget for SciTeX Cloud is used up, so free "
        f"calls are paused until {resets_at_text()}. Calls paid from purchased "
        "credit keep running: add credit in Billing."
    )


__all__ = [
    "CODE",
    "free_cap_reached",
    "free_usage_usd",
    "refusal_detail",
    "resets_at",
    "resets_at_text",
    "seconds_to_reset",
]
