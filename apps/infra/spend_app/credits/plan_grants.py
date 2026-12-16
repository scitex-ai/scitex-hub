"""The monthly plans' included usage credit, granted per paid invoice.

A monthly plan (Academic / General) includes usage credit each billing period;
the amount is the plan's pricing.json row (``included_compute_credit``), read
through ``catalog.plan_terms``, never restated here.

The billing period is the SUBSCRIPTION's, not the calendar month, so the grant
follows the provider's invoices: every paid invoice of a plan subscription is
one period, including the first-month-free invoice of $0 that Stripe issues
when the subscription starts. For that invoice:

1. whatever is left of the previous grant EXPIRES (unused included credit does
   not roll over, like the free grant);
2. the plan's included credit is added to the grant bucket.

Idempotent by invoice id (``plan-grant:<invoice>``), so ``invoice.paid`` and
``invoice.payment_succeeded`` for one invoice, a Stripe retry, and the
browser's return read-back all grant once. Purchased credit is never touched.
While a plan is current, the calendar-month free grant is not added
(:func:`on_paid_plan`, used by ``grants.ensure_monthly_grant``).
"""

from __future__ import annotations

import logging
from decimal import Decimal

from django.db import transaction

from ..credit_models import CreditEntry
from . import ledger

logger = logging.getLogger("scitex")

#: A subscription in one of these states holds its plan (includes the trial).
PAID_PLAN_STATUSES = ("trialing", "active", "past_due")


def _field(obj, name, default=None):
    from apps.infra.public_app.services.stripe_setup import _field as field

    return field(obj, name, default)


def _as_dict(obj) -> dict:
    if not obj:
        return {}
    if isinstance(obj, dict):
        return dict(obj)
    to_dict = getattr(obj, "to_dict", None)
    return dict(to_dict()) if callable(to_dict) else {}


def invoice_subscription(invoice) -> tuple[str, dict]:
    """``(subscription id, subscription metadata)`` an invoice was issued for.

    API 2025-03-31 and later put both under ``parent.subscription_details``;
    earlier versions had ``subscription`` and ``subscription_details`` at the
    top level. Both shapes are read, so the hub works whichever API version the
    Stripe account (or ``stripe listen``) delivers. ``("", {})`` for an invoice
    that is not a subscription's (a credit pack's receipt invoice).
    """
    details = _field(_field(invoice, "parent"), "subscription_details")
    if details:
        sub = _field(details, "subscription") or ""
        return (_field(sub, "id") or sub or ""), _as_dict(_field(details, "metadata"))
    sub = _field(invoice, "subscription") or ""
    legacy = _field(invoice, "subscription_details") or {}
    return (_field(sub, "id") or sub or ""), _as_dict(_field(legacy, "metadata"))


def on_paid_plan(user) -> bool:
    """Whether a provider-confirmed paid plan currently holds this account."""
    from apps.infra.public_app.models import PlanSubscription

    return (
        PlanSubscription.objects.filter(user=user, status__in=PAID_PLAN_STATUSES)
        .exclude(pricing_id="")
        .exists()
    )


def _resolve(subscription_id: str, metadata: dict):
    """``(user, pricing_id)`` from the metadata we wrote, else the mirrored row."""
    from django.contrib.auth import get_user_model

    from apps.infra.public_app.models import PlanSubscription

    user, pricing_id = None, metadata.get("pricing_id") or ""
    if metadata.get("user_pk"):
        user = get_user_model().objects.filter(pk=int(metadata["user_pk"])).first()
    row = PlanSubscription.objects.filter(
        provider_subscription_id=subscription_id
    ).first()
    if row is not None:
        user = user or row.user
        pricing_id = pricing_id or row.pricing_id
    return user, pricing_id


def grant_for_invoice(invoice):
    """Grant the plan's included credit for one PAID subscription invoice.

    Returns the grant entry, or ``None`` when the invoice is not a paid plan
    period (unpaid, no subscription, unknown account, or a $0 plan).
    """
    from apps.infra.spend_app.services import catalog

    invoice_id = _field(invoice, "id") or ""
    if not invoice_id or _field(invoice, "status") != "paid":
        return None
    subscription_id, metadata = invoice_subscription(invoice)
    if not subscription_id:
        return None
    user, pricing_id = _resolve(subscription_id, metadata)
    if user is None or not pricing_id or pricing_id == catalog.FREE_PLAN_ID:
        logger.warning(
            "paid invoice %s (subscription %s) maps to no paid plan; no credit granted",
            invoice_id,
            subscription_id,
        )
        return None
    amount = catalog.plan_terms(pricing_id).included_compute_credit_usd
    key = f"plan-grant:{invoice_id}"
    with transaction.atomic():
        existing = CreditEntry.objects.filter(idempotency_key=key).first()
        if existing is not None:
            return existing
        account = ledger.account_for(user)
        leftover = account.grant_balance_usd
        if leftover > 0:
            ledger.append(
                account,
                kind=CreditEntry.Kind.EXPIRY,
                idempotency_key=f"plan-expiry:{invoice_id}",
                grant_delta=-leftover,
                detail={"reason": "plan period renewed", "invoice": invoice_id},
            )
        entry, _created = ledger.grant(
            user,
            Decimal(amount),
            idempotency_key=key,
            detail={
                "source": "plan_monthly_credit",
                "pricing_id": pricing_id,
                "invoice": invoice_id,
                "subscription": subscription_id,
                "billing_reason": _field(invoice, "billing_reason") or "",
            },
        )
    logger.info(
        "Granted %s plan credit %s to user %s (invoice %s)",
        pricing_id,
        amount,
        user.pk,
        invoice_id,
    )
    return entry


__all__ = [
    "PAID_PLAN_STATUSES",
    "grant_for_invoice",
    "invoice_subscription",
    "on_paid_plan",
]
