"""What one call or one job was charged, read from the ledger.

An answer that says whether something was charged says what the ledger holds,
never what a rule would lead to: the amounts are those of the debits the meter
wrote, less what was given back and what nobody pays (:func:`_paid`).
"""

from __future__ import annotations

from decimal import Decimal

from ..credit_models import CreditEntry

ZERO = Decimal("0")


def _paid(idempotency_key: str) -> Decimal:
    """What a debit takes from its payer: the credit it used, and on a plan billed
    by use what lies on top of the credit, up to the spending cap. A call that
    began with the last of the credit runs to its end; the rest is not charged."""
    entry = (
        CreditEntry.objects.filter(
            idempotency_key=idempotency_key, kind=CreditEntry.Kind.DEBIT
        )
        .select_related("account__user")
        .first()
    )
    if entry is None:
        return ZERO
    on_top = Decimal(str((entry.detail or {}).get("shortfall_usd") or "0"))
    return entry.rated_usd - on_top + min(on_top, _room_under_the_cap(entry))


def _room_under_the_cap(entry) -> Decimal:
    """What the payer's cap still allowed when *entry* was booked."""
    from ..services import gate
    from . import ledger, plan

    user = entry.account.user
    if user is None or not plan.overage_metered(user):
        return ZERO
    before = ledger.overage_usd(user, period=entry.period, until=entry.created_at)
    return max(gate.effective_cap(user)[0] - before, ZERO)


def for_call(request_id) -> Decimal:
    """USD debited for the API call ``request_id`` (0: nothing, or not booked)."""
    return _paid(f"api:{request_id}:call") if request_id else ZERO


def for_compute_job(job_id) -> Decimal:
    """USD debited for a finished compute job (``light_jobs.meter_job``)."""
    return _paid(f"api:light-job-{job_id}:{job_id}")


def told(usd: Decimal) -> dict:
    """The fields of an answer: ``charged``, and the amount when there is one."""
    if usd <= 0:
        return {"charged": False}
    return {"charged": True, "charged_usd": format(usd.normalize(), "f")}


__all__ = ["for_call", "for_compute_job", "told"]


# EOF
