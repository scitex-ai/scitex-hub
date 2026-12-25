"""Bill a monthly plan's metered overage to the holder's card at each period end.

A monthly plan (Academic / General) includes usage credit each period
(``plan_grants``) and keeps running past it, up to the holder's monthly spend
cap (``services.api_admission``). The usage the balance could not cover is the
overage, booked on the ledger as debit shortfalls (``ledger.overage_usd``).
This module turns one period's overage into one line on the holder's invoice:

``invoice.created`` of a renewal (Stripe opens the next period's invoice as a
    DRAFT and waits before finalizing it): the period that just ended is closed
    and its overage is added to that draft as an invoice item. The renewal
    invoice then shows the plan fee and the overage together, and is paid as
    one charge.
``invoice.paid`` of a renewal whose period was not closed yet (the
    ``invoice.created`` event was not delivered, or the invoice was finalized
    at once, as an early trial end does): the period is closed and its overage
    is charged on its own invoice right away.
``customer.subscription.deleted`` (a cancelled plan reached its end): the last
    period is closed the same way, on its own invoice.

Rules:

* **One period, one charge.** ``OverageCharge.period_key`` is unique
  (``invoice:<renewal invoice>`` / ``final:<subscription>``) and is also the
  Stripe idempotency key, so a retried event, the two paid events of one
  invoice, or a replay add nothing twice. Windows are contiguous per account:
  each starts where the previous one ended.
* **Never above the cap, per invoice and per calendar month.** The charge is
  ``min(overage, cap)``, rounded DOWN to the cent; the table has CHECK
  constraints for both bounds. When a month has two invoices, the second one
  charges only what the cap leaves after that month's use before it.
* **One pricing source.** The cap is the holder's ``SpendControl`` value clamped
  to the plan's maximum, else the plan's default (pricing.json via
  ``gate.effective_cap``); the overage is the rate card's price of the usage.
  Nothing here restates an amount.
* **TEST keys only.** With a live key the period is still recorded, as
  ``held``, and nothing is sent to the provider: live payments are a separate,
  reviewed switch.
"""

from __future__ import annotations

import logging
from datetime import datetime
from datetime import timezone as dt_timezone
from decimal import ROUND_DOWN, Decimal

from django.db import transaction
from django.utils import timezone

from ..credit_models import CreditAccount, CreditEntry, OverageCharge
from . import ledger
from .plan_grants import _field, invoice_subscription

logger = logging.getLogger("scitex")

ZERO = Decimal("0")
CENT = Decimal("0.01")
#: Invoices that open a subscription rather than close a period.
OPENING_REASONS = frozenset({"subscription_create"})
#: ``metadata.kind`` of an overage charged on its own invoice.
INVOICE_KIND = "plan_overage"


def description(row: OverageCharge) -> str:
    """The line the holder reads on the invoice and the receipt."""
    return (
        f"Usage beyond the included credit, {row.window_start:%Y-%m-%d} to "
        f"{row.window_end:%Y-%m-%d} (capped at ${row.cap_usd:.2f})"
    )


def _when(unix_seconds):
    if not unix_seconds:
        return None
    return datetime.fromtimestamp(int(unix_seconds), tz=dt_timezone.utc)


def _subscription(subscription_id: str):
    from apps.infra.public_app.models import PlanSubscription

    return PlanSubscription.objects.filter(
        provider_subscription_id=subscription_id
    ).first()


def _window_start(user, sub) -> datetime:
    """Where the next window starts: the previous one's end, else the plan's start."""
    last = (
        OverageCharge.objects.filter(user=user).order_by("-window_end", "-pk").first()
    )
    if last is not None:
        return last.window_end
    starts = [t for t in (sub.trial_start, sub.created_at) if t is not None]
    return min(starts) if starts else timezone.now()


def _within_the_months_cap(user, start, until, cap: Decimal) -> Decimal:
    """The window's overage, each calendar month (UTC) only up to its cap.

    What a month used before the window counts first: an earlier invoice of the
    same month has charged it.
    """
    window = {"since": start, "until": until}
    months = set(
        ledger.entries(user, kind=CreditEntry.Kind.DEBIT, **window)
        .order_by()
        .values_list("period", flat=True)
    )
    total = ZERO
    for month in months:
        used = max(ledger.overage_usd(user, period=month, **window), ZERO)
        before = max(ledger.overage_usd(user, period=month, until=start), ZERO)
        total += min(used, max(cap - before, ZERO))
    return total


def close_period(sub, *, period_key: str, until=None) -> tuple[OverageCharge, bool]:
    """Record the overage of the window ending at ``until``. Idempotent by ``period_key``.

    Returns ``(row, created)``. The account's credit row is locked while the
    window is computed, so two events for one account cannot open overlapping
    windows.
    """
    from apps.infra.spend_app.services import gate

    user = sub.user
    now = timezone.now()
    until = min(until or now, now)
    with transaction.atomic():
        account = ledger.account_for(user)
        CreditAccount.objects.select_for_update().filter(pk=account.pk).first()
        existing = OverageCharge.objects.filter(period_key=period_key).first()
        if existing is not None:
            return existing, False
        start = _window_start(user, sub)
        until = max(until, start)
        metered = max(ledger.overage_usd(user, since=start, until=until), ZERO)
        cap = gate.effective_cap(user, pricing_id=sub.pricing_id or None)[0]
        cap = Decimal(cap)
        due = min(metered, cap, _within_the_months_cap(user, start, until, cap))
        billed = due.quantize(CENT, rounding=ROUND_DOWN)
        cents = int(billed * 100)
        row = OverageCharge.objects.create(
            user=user,
            period_key=period_key,
            subscription_id=sub.provider_subscription_id,
            customer_id=sub.provider_customer_id or "",
            pricing_id=sub.pricing_id or "",
            window_start=start,
            window_end=until,
            metered_usd=metered,
            cap_usd=cap,
            billed_usd=billed,
            amount_cents=cents,
            status=(
                OverageCharge.Status.PENDING
                if cents > 0
                else OverageCharge.Status.NOTHING
            ),
        )
    logger.info(
        "overage period %s for user %s: metered $%s, cap $%s, billed $%s",
        period_key,
        user.pk,
        metered,
        cap,
        billed,
    )
    return row, True


def _test_mode(provider) -> bool:
    from apps.infra.public_app.services.billing_provider import key_environment

    return key_environment(getattr(provider, "secret_key", "")) == "test"


def _metadata(row: OverageCharge) -> dict:
    return {
        "kind": INVOICE_KIND,
        "user_pk": str(row.user_id),
        "period_key": row.period_key,
        "subscription": row.subscription_id,
        "pricing_id": row.pricing_id,
    }


def _invoice_payment_method(client, subscription_id: str) -> str:
    """The card the plan is paid with (Checkout stores it on the subscription)."""
    try:
        remote = client.Subscription.retrieve(subscription_id)
    except Exception:  # noqa: BLE001 - the customer's default card is used instead
        return ""
    pm = _field(remote, "default_payment_method") or ""
    return _field(pm, "id") or pm or ""


def _charge_on_its_own(row: OverageCharge, client) -> None:
    """A pending item, then an invoice that sweeps it in, finalized and paid now."""
    key = f"scitex-overage-{row.period_key}"
    item = client.InvoiceItem.create(
        customer=row.customer_id,
        amount=row.amount_cents,
        currency="usd",
        description=description(row),
        metadata=_metadata(row),
        idempotency_key=f"{key}-item",
    )
    params = {
        "customer": row.customer_id,
        "collection_method": "charge_automatically",
        "pending_invoice_items_behavior": "include",
        "auto_advance": True,
        "description": "SciTeX Cloud: usage beyond the included credit",
        "metadata": _metadata(row),
    }
    card = _invoice_payment_method(client, row.subscription_id)
    if card:
        params["default_payment_method"] = card
    invoice = client.Invoice.create(**params, idempotency_key=f"{key}-invoice")
    invoice_id = _field(invoice, "id") or ""
    finalized = client.Invoice.finalize_invoice(
        invoice_id, idempotency_key=f"{key}-finalize"
    )
    row.invoice_item_id = _field(item, "id") or ""
    row.invoice_id = invoice_id
    row.hosted_invoice_url = _field(finalized, "hosted_invoice_url") or ""
    try:
        client.Invoice.pay(invoice_id, idempotency_key=f"{key}-pay")
    except Exception as exc:  # noqa: BLE001 - a declined card is dunning's job
        # Stripe reports the failure as invoice.payment_failed, which starts
        # the dunning flow; the line stays on the invoice for the retry.
        logger.warning("overage invoice %s not paid at once: %s", invoice_id, exc)


def charge(
    row: OverageCharge, *, provider, draft_invoice_id: str = ""
) -> OverageCharge:
    """Send a PENDING period's overage to the provider; returns the row as stored.

    With ``draft_invoice_id`` the overage becomes a line of that (renewal)
    invoice; otherwise it is charged on its own invoice. A provider error is
    recorded on the row (``error``) and leaves it PENDING for the next event.
    """
    if row.status != OverageCharge.Status.PENDING:
        return row
    if not _test_mode(provider):
        row.status = OverageCharge.Status.HELD
        row.error = "not sent: live payments are off (Stripe TEST keys only)"
        row.save(update_fields=["status", "error", "updated_at"])
        logger.warning("overage %s held: not a Stripe test key", row.period_key)
        return row
    try:
        client = provider._client()
        if draft_invoice_id:
            item = client.InvoiceItem.create(
                customer=row.customer_id,
                invoice=draft_invoice_id,
                amount=row.amount_cents,
                currency="usd",
                description=description(row),
                metadata=_metadata(row),
                idempotency_key=f"scitex-overage-{row.period_key}-line",
            )
            row.invoice_item_id = _field(item, "id") or ""
            row.invoice_id = draft_invoice_id
        else:
            _charge_on_its_own(row, client)
    except Exception as exc:  # noqa: BLE001 - recorded on the row, retried on the next event
        row.error = f"{type(exc).__name__}: {exc}"[:1000]
        row.save(update_fields=["error", "updated_at"])
        logger.exception("overage %s not sent to Stripe", row.period_key)
        return row
    row.status = OverageCharge.Status.INVOICED
    row.error = ""
    row.save(
        update_fields=[
            "status",
            "error",
            "invoice_id",
            "invoice_item_id",
            "hosted_invoice_url",
            "updated_at",
        ]
    )
    return row


def _closing_subscription(invoice):
    """The mirrored plan a period-closing subscription invoice belongs to, else None."""
    if (_field(invoice, "billing_reason") or "") in OPENING_REASONS:
        return None
    subscription_id, _metadata_ = invoice_subscription(invoice)
    if not subscription_id:
        return None
    sub = _subscription(subscription_id)
    if sub is None or not sub.pricing_id:
        return None
    return sub


def on_invoice_created(invoice, *, provider) -> OverageCharge | None:
    """A renewal invoice was opened: close the period and add its overage to it."""
    sub = _closing_subscription(invoice)
    if sub is None:
        return None
    invoice_id = _field(invoice, "id") or ""
    row, _created = close_period(
        sub, period_key=f"invoice:{invoice_id}", until=_when(_field(invoice, "created"))
    )
    draft = invoice_id if _field(invoice, "status") == "draft" else ""
    return charge(row, provider=provider, draft_invoice_id=draft)


def on_invoice_paid(invoice, *, provider) -> OverageCharge | None:
    """Mark the overage on this invoice paid; close a period no event closed yet."""
    invoice_id = _field(invoice, "id") or ""
    if not invoice_id or _field(invoice, "status") != "paid":
        return None
    on_it = OverageCharge.objects.filter(invoice_id=invoice_id).exclude(
        status=OverageCharge.Status.PAID
    )
    url = _field(invoice, "hosted_invoice_url") or ""
    for row in on_it:
        row.status = OverageCharge.Status.PAID
        row.hosted_invoice_url = url or row.hosted_invoice_url
        row.save(update_fields=["status", "hosted_invoice_url", "updated_at"])
    sub = _closing_subscription(invoice)
    if sub is None:
        return None
    row, _created = close_period(
        sub, period_key=f"invoice:{invoice_id}", until=_when(_field(invoice, "created"))
    )
    if row.invoice_id == invoice_id:
        return row
    # The renewal was finalized before its overage line could be added.
    return charge(row, provider=provider)


def on_invoice_failed(invoice) -> int:
    """The invoice carrying an overage line was not paid (dunning takes over)."""
    invoice_id = _field(invoice, "id") or ""
    if not invoice_id:
        return 0
    return OverageCharge.objects.filter(
        invoice_id=invoice_id, status=OverageCharge.Status.INVOICED
    ).update(status=OverageCharge.Status.FAILED, updated_at=timezone.now())


def on_subscription_ended(subscription, *, provider) -> OverageCharge | None:
    """A plan ended: its last period's overage is charged on its own invoice."""
    subscription_id = _field(subscription, "id") or ""
    sub = _subscription(subscription_id) if subscription_id else None
    if sub is None or not sub.pricing_id:
        return None
    ended = _when(_field(subscription, "ended_at")) or _when(
        _field(subscription, "canceled_at")
    )
    row, _created = close_period(
        sub, period_key=f"final:{subscription_id}", until=ended
    )
    return charge(row, provider=provider)


def charges_for(user, *, limit: int = 12) -> list[OverageCharge]:
    """The account's closed periods that had overage, newest first (Billing page)."""
    return list(
        OverageCharge.objects.filter(user=user)
        .exclude(status=OverageCharge.Status.NOTHING)
        .order_by("-window_end", "-pk")[:limit]
    )


def unbilled_usd(sub) -> Decimal:
    """The current period's overage so far, before the cap (Billing page)."""
    since = _window_start(sub.user, sub)
    return max(ledger.overage_usd(sub.user, since=since), ZERO)


__all__ = [
    "INVOICE_KIND",
    "charge",
    "charges_for",
    "close_period",
    "description",
    "on_invoice_created",
    "on_invoice_failed",
    "on_invoice_paid",
    "on_subscription_ended",
    "unbilled_usd",
]
