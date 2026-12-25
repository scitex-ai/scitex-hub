"""The credit ledger: the ONLY code that writes ``CreditEntry`` or a balance.

Every movement goes through :func:`append`:

1. the account row is locked (``SELECT ... FOR UPDATE``), so concurrent debits
   for one account serialise;
2. an entry with the same ``idempotency_key`` is returned as is (a replayed
   meter event, webhook or grant run changes nothing);
3. the new balances are computed and must be >= 0 (the database CHECK
   constraints are the second line of defence);
4. the entry is chained to the account's previous entry by hash.

Debits draw the grant bucket first (it expires at month end), then paid credit.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from decimal import Decimal

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone

from ..credit_models import CreditAccount, CreditEntry

logger = logging.getLogger("scitex")

ZERO = Decimal("0")
#: Cache lifetime of :func:`has_paid_credit` (the API admission hot path).
PAID_CREDIT_CACHE_SECONDS = 60


@dataclass(frozen=True)
class Balance:
    grant_usd: Decimal
    paid_usd: Decimal

    @property
    def total_usd(self) -> Decimal:
        return self.grant_usd + self.paid_usd


@dataclass(frozen=True)
class DebitResult:
    entry: CreditEntry
    created: bool
    #: What the usage cost minus what could be debited (> 0 only if the
    #: balance ran out during a call that was admitted while it was positive).
    shortfall_usd: Decimal


def current_period(now=None) -> str:
    return (now or timezone.now()).strftime("%Y-%m")


def account_for(user) -> CreditAccount:
    account, _ = CreditAccount.objects.get_or_create(
        user=user, defaults={"kind": CreditAccount.Kind.USER}
    )
    return account


def promotion_account() -> CreditAccount:
    try:
        account, _ = CreditAccount.objects.get_or_create(
            kind=CreditAccount.Kind.PROMOTION, user=None
        )
    except IntegrityError:  # a concurrent first use created it
        account = CreditAccount.objects.get(kind=CreditAccount.Kind.PROMOTION)
    return account


def _canonical(fields: dict) -> str:
    return json.dumps(fields, sort_keys=True, separators=(",", ":"), default=str)


def row_hash(prev_hash: str, fields: dict) -> str:
    return hashlib.sha256((prev_hash + _canonical(fields)).encode()).hexdigest()


def _hashed_fields(entry: CreditEntry) -> dict:
    return {
        "account": entry.account_id,
        "kind": entry.kind,
        "grant_delta_usd": str(entry.grant_delta_usd),
        "paid_delta_usd": str(entry.paid_delta_usd),
        "rated_usd": str(entry.rated_usd),
        "grant_balance_after_usd": str(entry.grant_balance_after_usd),
        "paid_balance_after_usd": str(entry.paid_balance_after_usd),
        "idempotency_key": entry.idempotency_key,
        "period": entry.period,
        "token_id": entry.token_id,
        "operation_id": entry.operation_id,
        "usage_kind": entry.usage_kind,
        "request_id": entry.request_id,
        "detail": entry.detail,
        "created_at": entry.created_at.isoformat(),
    }


def append(
    account: CreditAccount,
    *,
    kind: str,
    idempotency_key: str,
    grant_delta=ZERO,
    paid_delta=ZERO,
    rated=ZERO,
    period: str | None = None,
    token_id: str = "",
    operation_id: str = "",
    usage_kind: str = "",
    request_id: str = "",
    detail: dict | None = None,
) -> tuple[CreditEntry, bool]:
    """Append one entry and move the balance. Returns ``(entry, created)``."""
    with transaction.atomic():
        locked = CreditAccount.objects.select_for_update().get(pk=account.pk)
        existing = CreditEntry.objects.filter(idempotency_key=idempotency_key).first()
        if existing is not None:
            return existing, False
        grant_after = locked.grant_balance_usd + Decimal(grant_delta)
        paid_after = locked.paid_balance_usd + Decimal(paid_delta)
        if grant_after < 0 or paid_after < 0:
            raise ValueError(
                f"credit entry {idempotency_key!r} would make account {locked.pk} negative"
            )
        entry = CreditEntry(
            account=locked,
            kind=kind,
            grant_delta_usd=Decimal(grant_delta),
            paid_delta_usd=Decimal(paid_delta),
            rated_usd=Decimal(rated),
            grant_balance_after_usd=grant_after,
            paid_balance_after_usd=paid_after,
            idempotency_key=idempotency_key,
            period=period or current_period(),
            token_id=(token_id or "")[:32],
            operation_id=(operation_id or "")[:200],
            usage_kind=(usage_kind or "")[:64],
            request_id=(request_id or "")[:200],
            detail=detail or {},
            prev_hash=locked.head_hash,
            created_at=timezone.now(),
        )
        # Round-trip the amounts through the column precision before hashing,
        # so verify_account (which reads them back) computes the same hash.
        for name in (
            "grant_delta_usd",
            "paid_delta_usd",
            "rated_usd",
            "grant_balance_after_usd",
            "paid_balance_after_usd",
        ):
            setattr(entry, name, getattr(entry, name).quantize(Decimal("0.000001")))
        entry.row_hash = row_hash(entry.prev_hash, _hashed_fields(entry))
        entry.save()
        locked.grant_balance_usd = entry.grant_balance_after_usd
        locked.paid_balance_usd = entry.paid_balance_after_usd
        locked.head_hash = entry.row_hash
        locked.save(
            update_fields=[
                "grant_balance_usd",
                "paid_balance_usd",
                "head_hash",
                "updated_at",
            ]
        )
    if locked.user_id:
        cache.delete(_paid_cache_key(locked.user_id))
    return entry, True


def grant(user, amount_usd, *, idempotency_key, period=None, detail=None):
    return append(
        account_for(user),
        kind=CreditEntry.Kind.GRANT,
        idempotency_key=idempotency_key,
        grant_delta=Decimal(amount_usd),
        period=period,
        detail=detail,
    )


def purchase(user, amount_usd, *, idempotency_key, detail=None):
    return append(
        account_for(user),
        kind=CreditEntry.Kind.PURCHASE,
        idempotency_key=idempotency_key,
        paid_delta=Decimal(amount_usd),
        detail=detail,
    )


def debit(
    user,
    amount_usd,
    *,
    idempotency_key,
    token_id="",
    operation_id="",
    usage_kind="",
    request_id="",
    detail=None,
) -> DebitResult:
    """Debit ``amount_usd``, grant bucket first, never below zero.

    The call was admitted by :func:`credits.gate.require_credit` while the
    balance was positive; if it cost more than what was left, the debit takes
    the rest and records the shortfall instead of going negative.
    """
    account = account_for(user)
    amount = max(Decimal(amount_usd), ZERO)
    with transaction.atomic():
        locked = CreditAccount.objects.select_for_update().get(pk=account.pk)
        from_grant = min(amount, locked.grant_balance_usd)
        from_paid = min(amount - from_grant, locked.paid_balance_usd)
        shortfall = amount - from_grant - from_paid
        entry, created = append(
            locked,
            kind=CreditEntry.Kind.DEBIT,
            idempotency_key=idempotency_key,
            grant_delta=-from_grant,
            paid_delta=-from_paid,
            rated=amount,
            token_id=token_id,
            operation_id=operation_id,
            usage_kind=usage_kind,
            request_id=request_id,
            detail={
                **(detail or {}),
                **({"shortfall_usd": str(shortfall)} if shortfall else {}),
            },
        )
    if shortfall and created:
        logger.warning(
            "credit debit %s short by $%s (balance exhausted)",
            idempotency_key,
            shortfall,
        )
    return DebitResult(
        entry=entry, created=created, shortfall_usd=shortfall if created else ZERO
    )


def balance(user) -> Balance:
    account = CreditAccount.objects.filter(user=user).first()
    if account is None:
        return Balance(ZERO, ZERO)
    return Balance(account.grant_balance_usd, account.paid_balance_usd)


def _paid_cache_key(user_pk) -> str:
    return f"spend:credits:has-paid:{user_pk}"


def has_paid_credit(user) -> bool:
    """Whether the account holds PURCHASED credit (priority tier "paid")."""
    if user is None or not getattr(user, "pk", None):
        return False
    key = _paid_cache_key(user.pk)
    cached = cache.get(key)
    if cached is None:
        cached = balance(user).paid_usd > 0
        cache.set(key, cached, PAID_CREDIT_CACHE_SECONDS)
    return bool(cached)


def history(user, *, limit=50):
    return list(
        CreditEntry.objects.filter(account__user=user).order_by("-created_at", "-pk")[
            :limit
        ]
    )


def entries(
    user,
    *,
    kind: str | None = None,
    token_id: str | None = None,
    operation_id: str | None = None,
    since=None,
    until=None,
    period: str | None = None,
):
    """The user's own entries, newest first, narrowed by the given filters.

    ``since`` is inclusive and ``until`` exclusive. Only the user's own
    account is ever read: the promotion account has no user.
    """
    rows = CreditEntry.objects.filter(account__user=user)
    if kind:
        rows = rows.filter(kind=kind)
    if token_id is not None:
        rows = rows.filter(token_id=token_id)
    if operation_id:
        rows = rows.filter(operation_id=operation_id)
    if since is not None:
        rows = rows.filter(created_at__gte=since)
    if until is not None:
        rows = rows.filter(created_at__lt=until)
    if period:
        rows = rows.filter(period=period)
    return rows.order_by("-created_at", "-pk")


#: How :func:`usage_totals` may group debits.
USAGE_GROUPS = {
    "token": ("token_id",),
    "operation": ("operation_id",),
    "token_operation": ("token_id", "operation_id"),
}


def usage_totals(
    user, *, group_by="token", since=None, until=None, period=None
) -> list[dict]:
    """Debits grouped by API key prefix and/or operation, most spent first.

    Each row: the group's fields, ``calls``, ``rated_usd`` (what the usage
    cost) and ``from_grant_usd`` / ``from_paid_usd`` (what was taken from
    each bucket, positive). ``token_id`` "" is a signed-in browser session.
    """
    from django.db.models import Count, Sum

    fields = USAGE_GROUPS[group_by]
    rows = (
        entries(
            user,
            kind=CreditEntry.Kind.DEBIT,
            since=since,
            until=until,
            period=period,
        )
        .order_by()
        .values(*fields)
        .annotate(
            calls=Count("pk"),
            rated_usd=Sum("rated_usd"),
            grant_delta=Sum("grant_delta_usd"),
            paid_delta=Sum("paid_delta_usd"),
        )
        .order_by("-rated_usd", *fields)
    )
    return [
        {
            **{name: row[name] for name in fields},
            "calls": row["calls"],
            "rated_usd": row["rated_usd"] or ZERO,
            "from_grant_usd": -(row["grant_delta"] or ZERO),
            "from_paid_usd": -(row["paid_delta"] or ZERO),
        }
        for row in rows
    ]


def overage_usd(user, *, since=None, until=None, period=None) -> Decimal:
    """Rated usage the balance could not cover (debited as a shortfall).

    On a prepaid plan this is only the small overrun of a call admitted at a
    positive balance; on a metered plan it is the overage billed beyond the
    included credit, bounded by the holder's monthly cap.
    """
    from django.db.models import Sum

    totals = entries(
        user, kind=CreditEntry.Kind.DEBIT, since=since, until=until, period=period
    ).aggregate(
        rated=Sum("rated_usd"), grant=Sum("grant_delta_usd"), paid=Sum("paid_delta_usd")
    )
    return (
        (totals["rated"] or ZERO) + (totals["grant"] or ZERO) + (totals["paid"] or ZERO)
    )


def usage_by_key(user, *, period=None) -> list[dict]:
    """Debits this period grouped by API key prefix ("" = browser session)."""
    return usage_totals(user, group_by="token", period=period or current_period())


def verify_account(account: CreditAccount) -> list[str]:
    """Recompute the chain and the balances from the entries; list every problem."""
    problems, prev, grant_sum, paid_sum = [], "", ZERO, ZERO
    for entry in CreditEntry.objects.filter(account=account).order_by(
        "created_at", "pk"
    ):
        if entry.prev_hash != prev:
            problems.append(
                f"entry {entry.pk}: prev_hash does not match the previous row"
            )
        if row_hash(entry.prev_hash, _hashed_fields(entry)) != entry.row_hash:
            problems.append(f"entry {entry.pk}: row_hash does not match its contents")
        grant_sum += entry.grant_delta_usd
        paid_sum += entry.paid_delta_usd
        prev = entry.row_hash
    if (grant_sum, paid_sum) != (account.grant_balance_usd, account.paid_balance_usd):
        problems.append("cached balance differs from the sum of entries")
    if prev != account.head_hash:
        problems.append("head_hash differs from the newest entry")
    return problems
