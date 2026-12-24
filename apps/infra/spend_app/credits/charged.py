"""What one call or one job was charged, read from the ledger.

An answer that says whether something was charged says what the ledger holds,
never what a rule would lead to: the amounts are the ``rated_usd`` of the
debits the meter wrote, less what was given back.
"""

from __future__ import annotations

from decimal import Decimal

from ..credit_models import CreditEntry

ZERO = Decimal("0")


def _rated(idempotency_key: str) -> Decimal:
    amount = (
        CreditEntry.objects.filter(
            idempotency_key=idempotency_key, kind=CreditEntry.Kind.DEBIT
        )
        .values_list("rated_usd", flat=True)
        .first()
    )
    return amount or ZERO


def for_call(request_id) -> Decimal:
    """USD debited for the API call ``request_id`` (0: nothing, or not booked)."""
    return _rated(f"api:{request_id}:call") if request_id else ZERO


def for_compute_job(job_id) -> Decimal:
    """USD debited for a finished compute job (``light_jobs.meter_job``)."""
    return _rated(f"api:light-job-{job_id}:{job_id}")


def told(usd: Decimal) -> dict:
    """The fields of an answer: ``charged``, and the amount when there is one."""
    if usd <= 0:
        return {"charged": False}
    return {"charged": True, "charged_usd": format(usd.normalize(), "f")}


__all__ = ["for_call", "for_compute_job", "told"]


# EOF
