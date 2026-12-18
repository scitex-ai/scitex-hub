"""Subscribe to a monthly plan (Academic / General) through Stripe Checkout.

Beta decision 2026-12-15: card required, first month free, cancel anytime.
One hosted Checkout page (``mode="subscription"``) collects the card and starts
the subscription with the plan's free first period (``trial_period_days`` from
the plan's pricing.json row), so SciTeX never sees card data and never decides
a price: the Stripe price id is the one configured for that pricing.json row.

What happens after payment is the webhook's job (``stripe_provider``):
``customer.subscription.*`` mirrors the plan, ``invoice.paid`` grants the
period's included credit (``spend_app.credits.plan_grants``). The browser's
return is read back from Stripe as a backup (:func:`complete_from_return`),
because a dev hub behind an access proxy may not receive webhooks; both paths
are idempotent, so the plan and its credit are applied once.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from datetime import timezone as dt_timezone

from .billing_provider import (
    BillingOperationRefused,
    resolve_signup_plan,
    subscriptions_enabled,
    trial_days_for,
)
from .stripe_setup import _field

logger = logging.getLogger("scitex")

#: ``metadata.kind`` on the session and the subscription we create.
KIND = "plan_subscription"


def customer_id_for(user) -> str:
    """The Stripe customer this account already has, or ``""``."""
    from ..models import PlanSubscription
    from .stripe_setup import _existing_customer_id

    row = (
        PlanSubscription.objects.filter(user=user)
        .exclude(provider_customer_id="")
        .order_by("-created_at")
        .first()
    )
    if row is not None:
        return row.provider_customer_id
    return _existing_customer_id(user) or ""


def session_parameters(
    user,
    *,
    pricing_id,
    price_id,
    customer_id,
    success_url,
    cancel_url,
    first_subscription=True,
) -> dict:
    """The Checkout Session we ask Stripe for (pure, so it is testable offline).

    The free first month is for an account's FIRST plan only: subscribing again
    after a cancellation is charged from the start, or "first month free" would
    be free forever by cancelling and re-subscribing.
    """
    metadata = {"user_pk": str(user.pk), "pricing_id": pricing_id, "kind": KIND}
    subscription_data = {"metadata": metadata}
    trial_days = trial_days_for(pricing_id) if first_subscription else 0
    if trial_days:
        subscription_data["trial_period_days"] = trial_days
    params = {
        "mode": "subscription",
        "line_items": [{"price": price_id, "quantity": 1}],
        # Card required even though the first period costs nothing.
        "payment_method_collection": "always",
        "subscription_data": subscription_data,
        "client_reference_id": str(user.pk),
        "metadata": metadata,
        "success_url": success_url,
        "cancel_url": cancel_url,
    }
    if customer_id:
        params["customer"] = customer_id
    else:
        params["customer_email"] = getattr(user, "email", "") or None
    return params


def start_checkout(
    user, pricing_id, *, stripe_client, success_url, cancel_url, client_ip=""
) -> str:
    """Create the hosted page that subscribes ``user`` to ``pricing_id``; return its URL.

    Shares the credit-pack limits on how many payment pages one account or one
    IP may open (card-testing defence): a $0 first month is still a card check.
    """
    from apps.infra.spend_app.credits import grants, purchase

    if not subscriptions_enabled():
        raise BillingOperationRefused("Monthly plans are not open yet.")
    row = resolve_signup_plan(pricing_id)
    if row is None:
        raise BillingOperationRefused(f"The plan {pricing_id!r} is not offered online.")
    if not grants.is_email_verified(user):
        raise BillingOperationRefused(
            "Verify your email address before choosing a plan."
        )
    from .. import academic_eligibility

    academic_eligibility.require_for_plan(user, pricing_id)
    subscriptions = list(user.plan_subscriptions.all())
    if any(s.is_current for s in subscriptions):
        raise BillingOperationRefused("You already have a monthly plan.")
    try:
        purchase.check_checkout_rate(user, client_ip)
    except purchase.PurchaseUnavailable as exc:
        raise BillingOperationRefused(str(exc)) from exc
    from django.conf import settings

    price_id = (getattr(settings, "STRIPE_PRICE_IDS", {}) or {})[pricing_id]
    session = stripe_client.checkout.Session.create(
        **session_parameters(
            user,
            pricing_id=pricing_id,
            price_id=price_id,
            customer_id=customer_id_for(user),
            success_url=success_url,
            cancel_url=cancel_url,
            first_subscription=not subscriptions,
        ),
        idempotency_key=f"scitex-plan-{user.pk}-{pricing_id}-{uuid.uuid4().hex}",
    )
    return _field(session, "url")


def complete_from_return(user, session_id: str, *, stripe_client, provider):
    """Read the returned session back from Stripe; mirror the plan and grant its credit.

    Returns the local ``PlanSubscription``, or ``None`` while Stripe has not
    created the subscription yet.
    """
    from apps.infra.spend_app.credits import plan_grants

    if not session_id or not session_id.startswith("cs_"):
        return None
    session = stripe_client.checkout.Session.retrieve(
        session_id, expand=["subscription", "invoice"]
    )
    if str(_field(session, "client_reference_id") or "") != str(user.pk):
        raise BillingOperationRefused("That checkout does not belong to this account.")
    if _field(session, "mode") != "subscription":
        return None
    subscription = _field(session, "subscription")
    if not subscription or isinstance(subscription, str):
        return None
    row = provider._sync_subscription(subscription, user=user)
    provider._confirm_activation(row)
    invoice = _field(session, "invoice")
    if invoice and not isinstance(invoice, str):
        plan_grants.grant_for_invoice(invoice)
    return row


def invoices(user, *, stripe_client, limit: int = 12) -> list[dict]:
    """This account's plan invoices (receipts), newest first, read from Stripe."""
    customer_id = customer_id_for(user)
    if not customer_id:
        return []
    rows = []
    for invoice in stripe_client.Invoice.list(customer=customer_id, limit=limit).data:
        subscription_id = _field(
            _field(_field(invoice, "parent"), "subscription_details"), "subscription"
        ) or _field(invoice, "subscription")
        overage = (_field(_field(invoice, "metadata"), "kind") or "") == "plan_overage"
        if not subscription_id and not overage:
            continue  # a credit pack's invoice is listed with its pack
        rows.append(
            {
                "id": _field(invoice, "id"),
                "created": datetime.fromtimestamp(
                    int(_field(invoice, "created") or 0), tz=dt_timezone.utc
                ),
                "amount_paid_usd": (_field(invoice, "amount_paid") or 0) / 100,
                "status": _field(invoice, "status") or "",
                "hosted_invoice_url": _field(invoice, "hosted_invoice_url") or "",
                "invoice_pdf": _field(invoice, "invoice_pdf") or "",
            }
        )
    return rows


__all__ = [
    "KIND",
    "complete_from_return",
    "customer_id_for",
    "invoices",
    "session_parameters",
    "start_checkout",
]
