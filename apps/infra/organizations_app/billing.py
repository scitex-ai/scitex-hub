"""An organisation's Billing page, for its administrators (operator uid 3522, 2a).

An organisation's projects run in its SciTeX Workspace and are paid by its
service account (:mod:`.service_account`), the same account mechanism as a
person's. This page therefore shows what a person's Settings > Billing and
Spend controls show, read from the same building blocks keyed to that
account: the credit ledger (balance, history), the spend gate's account
status (plan, monthly cap, standing, this month's usage from the
``WorkloadSession`` rows) and the one purchasing switch
``credits.config.purchases_enabled``: while it is off there is no buy button,
exactly as on the personal page.

Only the organisation's administrators see it. A member is refused with a
sentence naming the administrators; anyone else gets a 404, as for its
settings.
"""

from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from .models import Organization


def _org_for_admin(request, username):
    """``(org, None)`` for an administrator, else ``(org, refusal response)``."""
    org = get_object_or_404(Organization, slug=username)
    if org.can_edit(request.user):
        return org, None
    if not org.memberships.filter(user=request.user).exists():
        raise Http404("No such organisation billing page.")
    return org, render(
        request,
        "organizations_app/billing_refused.html",
        {"organization": org, "admins": org.admin_usernames()},
        status=403,
    )


def billing_context(org) -> dict:
    """What the page shows for ``org``, read from its service account."""
    from apps.infra.spend_app.credits import config, ledger
    from apps.infra.spend_app.services import gate, policy
    from apps.infra.spend_app.views import display_lines
    from apps.workspace.console_app.services.workspace_owner import (
        payer_refusal_why,
    )

    purchases = config.purchases_enabled()
    packs = config.packs() if purchases else []
    context = {
        "organization": org,
        "active_section": "billing",
        "account": org.service_account,
        "purchases_enabled": purchases,
        "packs": packs,
        "usd_packs": any(p.currency == "usd" for p in packs),
        "buy_url": f"{org.get_billing_url()}buy/",
    }
    account = org.service_account
    if account is None:
        return context
    status = gate.account_status(account)
    # The same decision the spend gate makes when a member starts a run.
    decision = policy.decide(
        status.standing, status.level, policy.Action.START_COMPUTE, mode=status.mode
    )
    return {
        **context,
        "status": status,
        "lines": display_lines(status),
        "runs_refused_why": (
            payer_refusal_why(decision.code) if decision.refused else ""
        ),
        "balance": ledger.balance(account),
        "history": ledger.history(account, limit=50),
    }


@login_required
def org_billing(request, username):
    """GET /<org-slug>/settings/billing/ — the organisation's Billing page."""
    from apps.infra.spend_app.credits.views import complete_returned_purchase

    org, refusal = _org_for_admin(request, username)
    if refusal is not None:
        return refusal
    if org.service_account is not None:
        complete_returned_purchase(request, org.service_account)
    template = "organizations_app/settings/billing_section.html"
    context = {
        **billing_context(org),
        "purchase_result": request.GET.get("purchase", ""),
    }
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return render(request, template, context)
    context["section_template"] = template
    return render(request, "organizations_app/settings/settings_page.html", context)


@login_required
@require_POST
def org_buy_credits(request, username):
    """POST /<org-slug>/settings/billing/buy/ — an administrator buys credit
    for the organisation: the pack credits its service account, the
    administrator pays."""
    from apps.infra.spend_app.credits.purchase import PurchaseUnavailable
    from apps.infra.spend_app.credits.views import open_pack_checkout

    from .service_account import ServiceAccountUnavailable, service_account_for

    org, refusal = _org_for_admin(request, username)
    if refusal is not None:
        return refusal

    def account():
        try:
            return service_account_for(org)
        except ServiceAccountUnavailable as exc:  # shown on the page, nothing charged
            raise PurchaseUnavailable(str(exc)) from None

    return open_pack_checkout(request, account, org.get_billing_url())


__all__ = ["billing_context", "org_billing", "org_buy_credits"]
