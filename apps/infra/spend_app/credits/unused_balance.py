"""Outstanding PURCHASED credit at a moment, rebuilt from the hash-chained ledger.

Purchased credit never expires, so it is a prepaid payment instrument for the
issuer's own services (資金決済法, 自家型前払式支払手段). The law looks at the
UNUSED balance at each reference date, March 31 and September 30: once it
exceeds the statutory threshold, a notification and a deposit are due. This
module answers "how much purchased credit was unused at the end of that day
(JST)" from the ledger alone:

* only the paid bucket counts (credit packs, and their refunds or operator
  adjustments); the monthly free grant and plan credit are not prepaid
  instruments and are excluded;
* the balance of each user account is the ``paid_balance_after_usd`` of its
  last entry before the cut-off, and it is cross-checked against the sum of
  every ``paid_delta_usd`` before the cut-off;
* the chain up to the cut-off is re-verified (``prev_hash``/``row_hash``), so
  a figure is reported together with whether the rows it rests on are intact.

The promotion account holds no purchased credit and is never counted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db.models import Sum

from ..credit_models import CreditAccount, CreditEntry
from . import ledger

JST = ZoneInfo("Asia/Tokyo")
#: The statutory reference dates, (month, day).
REFERENCE_DATES = ((3, 31), (9, 30))
ZERO = Decimal("0")


@dataclass(frozen=True)
class UnusedPaidBalance:
    reference_date: date
    #: Entries created strictly before this instant are counted (the next
    #: day's 00:00 JST, i.e. the end of the reference date in Japan).
    cutoff: datetime
    unused_paid_usd: Decimal
    #: The same total from the summed deltas; equal on an intact ledger.
    unused_paid_from_deltas_usd: Decimal
    accounts_with_balance: int
    problems: list = field(default_factory=list)

    @property
    def consistent(self) -> bool:
        return (
            not self.problems
            and self.unused_paid_usd == self.unused_paid_from_deltas_usd
        )

    def as_dict(self) -> dict:
        return {
            "reference_date": self.reference_date.isoformat(),
            "cutoff": self.cutoff.isoformat(),
            "unused_paid_usd": str(self.unused_paid_usd),
            "unused_paid_from_deltas_usd": str(self.unused_paid_from_deltas_usd),
            "accounts_with_balance": self.accounts_with_balance,
            "consistent": self.consistent,
            "problems": list(self.problems),
        }


def cutoff_for(reference_date: date) -> datetime:
    """The end of ``reference_date`` in Japan: the next day's 00:00 JST."""
    return datetime.combine(reference_date + timedelta(days=1), time(0), tzinfo=JST)


def reference_dates(start: date, end: date) -> list[date]:
    """Every March 31 and September 30 from ``start`` to ``end``, inclusive."""
    out = []
    for year in range(start.year, end.year + 1):
        for month, day in REFERENCE_DATES:
            d = date(year, month, day)
            if start <= d <= end:
                out.append(d)
    return out


def latest_passed_reference_date(today: date | None = None) -> date:
    """The most recent reference date whose day (JST) has ended."""
    today = today or datetime.now(JST).date()
    candidates = reference_dates(date(today.year - 1, 1, 1), today - timedelta(days=1))
    return candidates[-1]


def _user_entries(cutoff: datetime):
    return CreditEntry.objects.filter(
        account__kind=CreditAccount.Kind.USER, created_at__lt=cutoff
    )


def _chain_problems(cutoff: datetime) -> list[str]:
    """Re-verify every user account's chain over the entries before ``cutoff``."""
    problems = []
    prev_by_account: dict[int, str] = {}
    rows = _user_entries(cutoff).order_by("account_id", "created_at", "pk")
    for entry in rows.iterator():
        prev = prev_by_account.get(entry.account_id, "")
        if entry.prev_hash != prev:
            problems.append(
                f"entry {entry.pk}: prev_hash does not match the previous row"
            )
        if (
            ledger.row_hash(entry.prev_hash, ledger._hashed_fields(entry))
            != entry.row_hash
        ):
            problems.append(f"entry {entry.pk}: row_hash does not match its contents")
        prev_by_account[entry.account_id] = entry.row_hash
    return problems


def unused_paid_balance(reference_date: date) -> UnusedPaidBalance:
    """Unused purchased credit at the end of ``reference_date`` (JST)."""
    cutoff = cutoff_for(reference_date)
    latest = (
        _user_entries(cutoff)
        .order_by("account_id", "-created_at", "-pk")
        .distinct("account_id")
        .values_list("paid_balance_after_usd", flat=True)
    )
    balances = list(latest)
    from_deltas = _user_entries(cutoff).aggregate(total=Sum("paid_delta_usd"))["total"]
    return UnusedPaidBalance(
        reference_date=reference_date,
        cutoff=cutoff,
        unused_paid_usd=sum(balances, ZERO),
        unused_paid_from_deltas_usd=from_deltas or ZERO,
        accounts_with_balance=sum(1 for b in balances if b > 0),
        problems=_chain_problems(cutoff),
    )


__all__ = [
    "JST",
    "REFERENCE_DATES",
    "UnusedPaidBalance",
    "cutoff_for",
    "latest_passed_reference_date",
    "reference_dates",
    "unused_paid_balance",
]
