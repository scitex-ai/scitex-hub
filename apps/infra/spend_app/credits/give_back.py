"""Give back the price of an accepted job that a fault of ours ended.

A call that fails at once is booked at zero (``meter``). A PDF compile is
priced when it is accepted (``settings.CREDITS["operation_fees_usd"]``) and
runs later in the compile workers; when the worker stops or the service is
turned off before the PDF is made, the price comes back.

The ledger is append-only, so nothing is deleted: a second entry of the same
kind, operation, key and month takes the debit back, bucket by bucket and in
the rated amount, so that the balance, the month's usage and a plan's overage
are what they were. Its key names the job, so a job is settled once.

Which debit belongs to a job: the compile service keeps the job with a hash of
its caller and the time it was accepted, and one accepted compile is one debit
of a fixed price. The first debit of that caller for that operation from that
time on, not given back yet, is the one.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta
from decimal import Decimal

from django.db import transaction

from ..credit_models import CreditAccount, CreditEntry
from . import ledger

logger = logging.getLogger("scitex")

COMPILE = "writer.compiles.create"
#: The debit is written right after the job was accepted.
WINDOW = timedelta(minutes=2)
KEY = "fault:"


def give_back(debit: CreditEntry, *, job_id: str, reason: str) -> bool:
    """Take *debit* back once for *job_id*; False when that was done before."""
    _entry, created = ledger.append(
        debit.account,
        kind=debit.kind,
        idempotency_key=f"{KEY}{job_id}",
        grant_delta=-debit.grant_delta_usd,
        paid_delta=-debit.paid_delta_usd,
        rated=-debit.rated_usd,
        period=debit.period,
        token_id=debit.token_id,
        operation_id=debit.operation_id,
        usage_kind=debit.usage_kind,
        request_id=debit.request_id,
        detail={
            "gives_back": debit.idempotency_key,
            "fault": "server",
            "reason": reason,
            "job_id": job_id,
        },
    )
    return created


def settle_call(request_id) -> bool:
    """Give back what the API call *request_id* cost, when our side broke its answer.

    The call itself had worked and was booked; then the Hub failed to finish it.
    """
    debit = (
        CreditEntry.objects.filter(
            idempotency_key=f"api:{request_id}:call",
            kind=CreditEntry.Kind.DEBIT,
            rated_usd__gt=0,
        )
        .select_related("account")
        .first()
        if request_id
        else None
    )
    if debit is None:
        return False
    return give_back(debit, job_id=f"call:{request_id}", reason="hub.answer_lost")


def _is_owner(debit: CreditEntry, owner: str) -> bool:
    """Whether the job's caller hash is that of the key or session debited."""
    identity = (
        f"token:{debit.token_id}"
        if debit.token_id
        else f"session:{debit.account.user_id}"
    )
    return hashlib.sha256(identity.encode()).hexdigest() == owner


def _debits_of(record: dict) -> list:
    """The debits that can be the one of the compile job *record*, oldest first."""
    accepted = datetime.fromisoformat(record["created_at"].replace("Z", "+00:00"))
    # The record's time is cut to the second.
    window = (accepted - timedelta(seconds=1), accepted + WINDOW)
    debits = CreditEntry.objects.filter(
        operation_id=COMPILE,
        kind=CreditEntry.Kind.DEBIT,
        created_at__range=window,
        rated_usd__gt=0,
    ).select_related("account")
    return [
        d for d in debits.order_by("created_at", "pk") if _is_owner(d, record["owner"])
    ]


def _settle(record: dict) -> bool:
    """Give back what the finished compile job *record* cost, if we ended it."""
    error = record.get("error") or {}
    job_id = str(record.get("id") or "")
    if not job_id or int(error.get("status") or 0) < 500:
        return False
    if CreditEntry.objects.filter(idempotency_key=f"{KEY}{job_id}").exists():
        return False
    mine = _debits_of(record)
    if not mine:
        return False
    with transaction.atomic():
        CreditAccount.objects.select_for_update().get(pk=mine[0].account_id)
        done = set(
            CreditEntry.objects.filter(
                idempotency_key__startswith=KEY, account=mine[0].account
            ).values_list("detail__gives_back", flat=True)
        )
        open_ = [d for d in mine if d.idempotency_key not in done]
        if not open_:
            return False
        return give_back(open_[0], job_id=job_id, reason=str(error.get("code") or ""))


def _record(job_id) -> dict | None:
    """The record of a finished compile job; ``None`` for another service's."""
    from apps.workspace.writer_app.services.compiler import finished_api_compiles

    found = finished_api_compiles(str(job_id)) if job_id else []
    return found[0] if found else None


def settle_compile(job_id) -> bool:
    """Settle one compile job by its id."""
    record = _record(job_id)
    return _settle(record) if record else False


def price_of_compile(job_id) -> Decimal:
    """USD the caller paid for a compile job and did not get back.

    Every accepted compile costs the same, so with several at once any of the
    caller's debits of that moment names the amount.
    """
    record = _record(job_id)
    if not record:
        return Decimal("0")
    if CreditEntry.objects.filter(idempotency_key=f"{KEY}{record['id']}").exists():
        return Decimal("0")
    debits = _debits_of(record)
    return debits[0].rated_usd if debits else Decimal("0")


def settle_all() -> int:
    """Settle every finished compile job that is still kept; how many got it back.

    For the callers who never ask for their job again.
    """
    from apps.workspace.writer_app.services.compiler import finished_api_compiles

    count = 0
    for record in finished_api_compiles():
        try:
            count += _settle(record)
        except (ValueError, KeyError):  # not a job: the others are settled
            logger.exception("compile job %s could not be settled", record.get("id"))
    return count


__all__ = [
    "give_back",
    "price_of_compile",
    "settle_all",
    "settle_call",
    "settle_compile",
]


# EOF
