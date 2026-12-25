"""``ApiUsageMeter``: the SDK's ``SCITEX_API_METER`` host hook.

The SDK calls ``record(event)`` once per /api/v1 call, after the response, and
once more when a job (e.g. a writer compile) finishes, with the same
``request_id`` and a ``job_id``. Each event becomes exactly one ledger entry:

* ``payer == "promotion"`` -> the promotion account (``usage_kind``, default
  ``public_compute``); the caller's balance is untouched;
* ``payer == "caller"``    -> a debit of the caller's account, attributed to
  the API key (``token_id``).

Idempotency key ``api:<request_id>:<job_id or "call">``, so a repeated
``record`` is a no-op. A failure here is logged loudly and never breaks the
response that has already been sent.

A call that ended by a fault on our side (a 5xx status, also the event of a job
whose worker or node was lost) is booked at zero: the entry says that it ran and
that it cost nothing.

The reads of the caller's own bill (:data:`UNBOOKED_OPERATIONS`) are not
booked: reading a balance or a history costs nothing and must not add rows to
the history being read (an agent polling its balance would otherwise fill it).
"""

from __future__ import annotations

import logging

from . import ledger, promotion, rates

logger = logging.getLogger("scitex")

#: Billing self-service (``hub_api/_credits.py``, ``_spend_caps.py``,
#: ``_academic_eligibility.py``): never booked.
UNBOOKED_OPERATIONS = frozenset(
    {
        "hub.credits.get",
        "hub.credit-entries.list",
        "hub.usage-totals.list",
        "hub.prices.list",
        "hub.academic-eligibilities.get",
        "hub.spend-caps.get",
        "hub.spend-caps.update",
        # the assistant pane's own usage on a project (reading a bill, too)
        "hub.assistant-months.get",
        # the user's own limit on the assistant: setting it costs nothing
        "hub.assistant-settings.get",
        "hub.assistant-settings.update",
    }
)


def _key(event: dict) -> str:
    return f"api:{event.get('request_id') or ''}:{event.get('job_id') or 'call'}"


def _our_fault(status) -> bool:
    return isinstance(status, int) and status >= 500


def record_event(event: dict):
    """Book one meter event. Returns the entry, or ``None`` if nothing was booked."""
    if not event.get("request_id"):
        logger.error(
            "meter event without request_id ignored: %s", event.get("operation_id")
        )
        return None
    if event.get("operation_id") in UNBOOKED_OPERATIONS:
        return None
    usd, breakdown = rates.price_event(event)
    if _our_fault(event.get("status")):
        usd, breakdown = rates.free_of_charge(breakdown)
    common = {
        "idempotency_key": _key(event),
        "token_id": event.get("token_id") or "",
        "operation_id": event.get("operation_id") or "",
        "request_id": event.get("request_id") or "",
    }
    detail = {
        **breakdown,
        "status": event.get("status"),
        "package": event.get("package"),
        "priority_class": event.get("priority_class"),
        "job_id": event.get("job_id"),
    }
    from apps.infra.spend_app.services import anon_compile

    # The SDK names a caller without an account by his address, in the place of
    # the key ("ip:203.0.113.7"). An entry is never deleted, so it keeps a hash.
    ip_key = common["token_id"]
    if not event.get("user_id"):
        common["token_id"] = ""
        if ip_key:
            detail["client"] = anon_compile.ip_hash(ip_key)
    if anon_compile.is_pool_event(event):
        # The anonymous compile pool: booked at the list price under its own
        # kind and ceiling.
        entry, _ = promotion.record_promotion_usage(
            anon_compile.booked_amount(event, usd),
            usage_kind=anon_compile.USAGE_KIND,
            detail=detail,
            **common,
        )
        anon_compile.after_booking(event, ip_key)
        return entry
    if event.get("payer") == "promotion":
        entry, _ = promotion.record_promotion_usage(
            usd,
            usage_kind=event.get("usage_kind") or "public_compute",
            user_id=event.get("user_id"),
            detail=detail,
            **common,
        )
        return entry
    user_id = event.get("user_id")
    if not user_id and str(event.get("caller") or "").startswith("anonymous:"):
        # An anonymous call of an always-public operation (API-A004) that the
        # public tier does not sponsor, e.g. hub.changes.list: there is no
        # payer and nothing to book. Not an error; logging one per call would
        # fill the error store.
        return None
    if not user_id:
        logger.error(
            "caller-paid meter event %s has no user_id; not booked",
            common["idempotency_key"],
        )
        return None
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.filter(pk=user_id).first()
    if user is None:
        logger.error(
            "meter event %s names unknown user %s", common["idempotency_key"], user_id
        )
        return None
    result = ledger.debit(
        user, usd, usage_kind=event.get("usage_kind") or "", detail=detail, **common
    )
    return result.entry


class ApiUsageMeter:
    """``SCITEX_API_METER = "apps.infra.spend_app.credits.meter:ApiUsageMeter"``."""

    @staticmethod
    def record(event: dict) -> None:
        try:
            record_event(dict(event or {}))
        except Exception:  # noqa: BLE001 - after the response; must not raise, must be seen
            logger.exception(
                "credit meter failed for %s", (event or {}).get("request_id")
            )


__all__ = ["ApiUsageMeter", "UNBOOKED_OPERATIONS", "record_event"]
