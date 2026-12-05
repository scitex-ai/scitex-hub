"""Settings > Billing for the Free plan + prepaid credits, and the credit-pack POST.

The page shows the balance (free grant and purchased credit), this month's
usage per API key, the full ledger history, and how to add credit. While
purchases are disabled (the default) it says "payments coming soon" and
offers no button.
"""

from __future__ import annotations

import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.client_ip import get_client_ip

from . import config, grants, ledger, purchase

logger = logging.getLogger("scitex")


def _stripe_client():
    from django.conf import settings

    from apps.infra.public_app.services.stripe_setup import build_stripe_client

    return build_stripe_client(getattr(settings, "STRIPE_SECRET_KEY", ""))


def _complete_returned_purchase(request) -> None:
    """Credit a pack the browser just paid for, read back from Stripe (webhook backup)."""
    if (
        request.GET.get("purchase") or ""
    ) != "complete" or not config.purchases_enabled():
        return
    try:
        entry = purchase.complete_from_return(
            request.user,
            (request.GET.get("session_id") or "").strip(),
            stripe_client=_stripe_client(),
        )
    except purchase.PurchaseUnavailable as exc:
        messages.error(request, str(exc))
        return
    except Exception as exc:  # noqa: BLE001 - the provider's answer is shown, never swallowed
        logger.exception("credit-pack return read-back failed for %s", request.user.pk)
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
    _complete_returned_purchase(request)
    grants.ensure_monthly_grant(request.user)
    receipts, receipts_error = _receipts(request)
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
        "receipts_error": receipts_error,
        "purchase_result": request.GET.get("purchase", ""),
    }
    return render(request, "spend_app/credits_billing.html", context)


@login_required
@require_POST
def buy_credits(request):
    billing = reverse("accounts_app:billing")
    if not config.purchases_enabled():
        messages.info(request, _("Payments are coming soon. Nothing was charged."))
        return redirect(billing)
    base = request.build_absolute_uri(billing)
    try:
        url = purchase.start_checkout(
            request.user,
            request.POST.get("pack", ""),
            stripe_client=_stripe_client(),
            # Stripe substitutes the session id; braces must stay unescaped.
            success_url=f"{base}?purchase=complete&session_id={{CHECKOUT_SESSION_ID}}",
            cancel_url=f"{base}?purchase=cancelled",
            client_ip=get_client_ip(request),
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


__all__ = ["buy_credits", "credits_billing"]
