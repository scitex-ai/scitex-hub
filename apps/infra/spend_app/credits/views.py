"""Settings > Billing for the Free plan + prepaid credits, and the credit-pack POST.

The page shows the balance (free grant and purchased credit), this month's
usage per API key, the full ledger history, and how to add credit. While
purchases are disabled (the default) it says "payments coming soon" and
offers no button.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.client_ip import get_client_ip

from . import config, grants, ledger, plan_grants, purchase

logger = logging.getLogger("scitex")


def _stripe_client():
    from django.conf import settings

    from apps.infra.public_app.services.stripe_setup import build_stripe_client

    return build_stripe_client(getattr(settings, "STRIPE_SECRET_KEY", ""))


def complete_returned_purchase(request, account=None) -> None:
    """Credit a pack the browser just paid for, read back from Stripe (webhook backup).

    ``account`` is the account the pack credits (default: the signed-in user;
    an organisation's billing page passes its service account).
    """
    account = account or request.user
    if (
        request.GET.get("purchase") or ""
    ) != "complete" or not config.purchases_enabled():
        return
    try:
        entry = purchase.complete_from_return(
            account,
            (request.GET.get("session_id") or "").strip(),
            stripe_client=_stripe_client(),
        )
    except purchase.PurchaseUnavailable as exc:
        messages.error(request, str(exc))
        return
    except Exception as exc:  # noqa: BLE001 - the provider's answer is shown, never swallowed
        logger.exception("credit-pack return read-back failed for %s", account.pk)
        messages.error(
            request,
            _(
                "We could not confirm the payment with Stripe yet (%(err)s). Refresh in a minute."
            )
            % {"err": type(exc).__name__},
        )
        return
    if entry is None:
        messages.info(
            request, _("Stripe has not confirmed the payment yet. Refresh in a minute.")
        )


def _complete_returned_subscription(request) -> None:
    """Mirror a plan the browser just subscribed to, read back from Stripe (webhook backup)."""
    from apps.infra.public_app.services import plan_checkout
    from apps.infra.public_app.services.billing_provider import (
        BillingOperationRefused,
        get_billing_provider,
        subscriptions_enabled,
    )

    if (
        request.GET.get("subscribe") or ""
    ) != "complete" or not subscriptions_enabled():
        return
    try:
        row = plan_checkout.complete_from_return(
            request.user,
            (request.GET.get("session_id") or "").strip(),
            stripe_client=_stripe_client(),
            provider=get_billing_provider(),
        )
    except BillingOperationRefused as exc:
        messages.error(request, str(exc))
        return
    except Exception as exc:  # noqa: BLE001 - the provider's answer is shown, never swallowed
        logger.exception("plan return read-back failed for %s", request.user.pk)
        messages.error(
            request,
            _(
                "We could not confirm the subscription with Stripe yet (%(err)s). Refresh in a minute."
            )
            % {"err": type(exc).__name__},
        )
        return
    if row is None:
        messages.info(
            request,
            _("Stripe has not confirmed the subscription yet. Refresh in a minute."),
        )


def _plan_context(request) -> dict:
    """The Plan card: current plan, trial / renewal / end date, cap, upgrades."""
    from apps.infra.public_app import academic_eligibility
    from apps.infra.public_app.models import PlanSubscription
    from apps.infra.public_app.plan_facts import plan_facts
    from apps.infra.public_app.services.billing_provider import (
        signup_plan_allowlist,
        subscriptions_enabled,
    )
    from apps.infra.spend_app.services import catalog, gate

    user = request.user
    facts = plan_facts(user)
    by_catalog = {
        entry.get("catalog_id"): entry["id"]
        for entry in (getattr(settings, "CLOUD_PLAN", {}) or {}).get("plans", ())
        if entry.get("catalog_id")
    }
    subscription = (
        PlanSubscription.objects.filter(
            user=user, status__in=plan_grants.PAID_PLAN_STATUSES
        )
        .exclude(pricing_id="")
        .order_by("-created_at")
        .first()
    )
    from apps.infra.public_app.plan_facts import current_plan_id

    pricing_id = catalog.plan_id_for(user)
    current = facts.plan(current_plan_id(user))
    cap, _is_default, terms = gate.effective_cap(user)
    upgrades = []
    if subscription is None and subscriptions_enabled():
        offered = {row["id"] for row in signup_plan_allowlist()}
        upgrades = [
            {
                "pricing_id": catalog_id,
                "plan": facts.plan(plan_id),
                # Why checkout would refuse it (Academic: the email domain and
                # its verification), so the page says so before Stripe opens.
                "refusal": academic_eligibility.refusal_for(user, catalog_id),
            }
            for catalog_id, plan_id in by_catalog.items()
            if catalog_id in offered
        ]
    trialing = (
        subscription is not None
        and subscription.status == "trialing"
        and subscription.trial_end is not None
    )
    from . import overage_billing

    return {
        "current_plan": current,
        "current_pricing_id": pricing_id,
        "subscription": subscription,
        "plan_trialing": trialing,
        # Usage beyond the included credit: this period so far (before the
        # cap), and each closed period's line as charged.
        "overage_so_far_usd": (
            overage_billing.unbilled_usd(subscription)
            if subscription is not None
            else None
        ),
        "overage_charges": overage_billing.charges_for(user),
        "spend_cap_usd": cap if subscription is not None else None,
        "spend_cap_max_usd": terms.max_cap_usd,
        "plan_upgrades": upgrades,
        "subscribe_result": request.GET.get("subscribe", ""),
    }


def _plan_invoices(request) -> tuple[list, str]:
    from apps.infra.public_app.services import plan_checkout
    from apps.infra.public_app.services.billing_provider import subscriptions_enabled

    if not subscriptions_enabled():
        return [], ""
    try:
        return plan_checkout.invoices(request.user, stripe_client=_stripe_client()), ""
    except Exception as exc:  # noqa: BLE001 - shown on the page
        logger.exception("plan invoice lookup failed for %s", request.user.pk)
        return [], type(exc).__name__


def _receipts(request) -> tuple[list, str]:
    if not config.purchases_enabled():
        return [], ""
    try:
        return purchase.receipts(request.user, stripe_client=_stripe_client()), ""
    except Exception as exc:  # noqa: BLE001 - shown on the page
        logger.exception("receipt lookup failed for %s", request.user.pk)
        return [], type(exc).__name__


@login_required
def credits_billing(request):
    complete_returned_purchase(request)
    _complete_returned_subscription(request)
    grants.ensure_monthly_grant(request.user)
    receipts, receipts_error = _receipts(request)
    plan_invoices, plan_invoices_error = _plan_invoices(request)
    period = ledger.current_period()
    packs = config.packs() if config.purchases_enabled() else []
    context = {
        "balance": ledger.balance(request.user),
        "email_verified": grants.is_email_verified(request.user),
        "period": period,
        "history": ledger.history(request.user, limit=50),
        "usage_by_key": ledger.usage_by_key(request.user, period=period),
        "purchases_enabled": config.purchases_enabled(),
        "packs": packs,
        # Shown next to USD-priced packs: the card issuer sets the yen amount.
        "usd_packs": any(p.currency == "usd" for p in packs),
        "receipts": receipts,
        "purchase_result": request.GET.get("purchase", ""),
        "plan_invoices": plan_invoices,
        "receipts_error": receipts_error or plan_invoices_error,
        **_plan_context(request),
    }
    return render(request, "spend_app/credits_billing.html", context)


@login_required
@require_POST
def buy_credits(request):
    return open_pack_checkout(
        request, lambda: request.user, reverse("accounts_app:billing")
    )


def open_pack_checkout(request, account_fn, billing: str):
    """Send the browser to Stripe for the posted pack; back to ``billing`` after.

    ``account_fn()`` returns the account the pack credits (called only once
    purchases are open, so a closed switch creates nothing); the signed-in
    user is the buyer. While purchases are off nothing is charged and the
    page says so.
    """
    if not config.purchases_enabled():
        messages.info(request, _("Payments are coming soon. Nothing was charged."))
        return redirect(billing)
    base = request.build_absolute_uri(billing)
    try:
        url = purchase.start_checkout(
            account_fn(),
            request.POST.get("pack", ""),
            stripe_client=_stripe_client(),
            # Stripe substitutes the session id; braces must stay unescaped.
            success_url=f"{base}?purchase=complete&session_id={{CHECKOUT_SESSION_ID}}",
            cancel_url=f"{base}?purchase=cancelled",
            client_ip=get_client_ip(request),
            buyer=request.user,
        )
    except purchase.PurchaseUnavailable as exc:
        messages.error(request, str(exc))
        return redirect(billing)
    except Exception as exc:  # noqa: BLE001 - Stripe refused; say so, charge nothing
        logger.exception("credit-pack checkout failed for %s", request.user.pk)
        messages.error(
            request,
            _("Stripe could not open the payment page (%(err)s). Nothing was charged.")
            % {"err": type(exc).__name__},
        )
        return redirect(billing)
    return redirect(url)


__all__ = [
    "buy_credits",
    "complete_returned_purchase",
    "credits_billing",
    "open_pack_checkout",
]
