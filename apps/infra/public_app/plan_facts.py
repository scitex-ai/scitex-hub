"""The SciTeX Cloud plan story, from ONE place (settings.CLOUD_PLAN).

Operator decision 2026-12-04: a free plan plus prepaid credits, no
subscriptions, card payment not live yet. Every surface that talks about the
plan — landing, signup, pricing, Billing, Spend controls, the first-login
welcome, the 特商法 pages and ``/api/me`` — reads :func:`plan_facts`
(templates through ``{% load plan_facts %}{% get_cloud_plan as cloud_plan %}``,
see ``templatetags/plan_facts.py``), so the
copy cannot disagree with itself again (card
hub-ux-pricing-story-inconsistent-20261204).

The allowances are read from the code that ENFORCES them, never restated:

* ``storage_gb``  — the storage quota the upload gate enforces
  (``config/settings/quotas.py``; per-user overrides in ``UserQuota``);
* ``compute_credit_usd`` — the monthly free credit the ledger grants
  (``spend_app.credits.config.free_monthly_grant_usd``);
* ``payment_live`` — whether credit can actually be bought
  (``spend_app.credits.config.purchases_enabled``; False by default);
* ``subscriptions`` — ``SUBSCRIPTIONS_ENABLED``, off by operator direction.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings
from django.utils.translation import gettext


@dataclass(frozen=True)
class PlanFacts:
    id: str
    name: str
    credit_model: str
    storage_gb: int
    compute_credit_usd: Decimal
    payment_live: bool
    subscriptions: bool
    contact_url: str


def _cloud_plan() -> dict:
    plan = getattr(settings, "CLOUD_PLAN", None)
    if not plan:
        raise RuntimeError(
            "settings.CLOUD_PLAN is missing; it is the single source of truth "
            "for the plan story (config/settings/settings_commerce.py)."
        )
    return plan


def free_storage_gb(user=None) -> int:
    """The storage allowance: the ENFORCED quota for ``user`` (or the default)."""
    if (
        user is not None
        and getattr(user, "is_authenticated", False)
        and getattr(user, "pk", None) is not None
    ):
        from config.settings.quotas import get_user_quotas

        return int(get_user_quotas(user)["storage"]["total_gb"])
    from config.settings.quotas import STORAGE_QUOTAS

    return int(STORAGE_QUOTAS["total_gb"])


def plan_facts(user=None) -> PlanFacts:
    from django.urls import reverse

    from apps.infra.public_app.services.billing_provider import subscriptions_enabled
    from apps.infra.spend_app.credits import config as credits

    plan = _cloud_plan()
    return PlanFacts(
        id=plan["id"],
        # Translated at call time (EN source "SciTeX Cloud Free"; ja catalog).
        name=gettext(plan["name"]),
        credit_model=plan["credit_model"],
        storage_gb=free_storage_gb(user),
        compute_credit_usd=credits.free_monthly_grant_usd(),
        payment_live=credits.purchases_enabled(),
        subscriptions=subscriptions_enabled(),
        contact_url=reverse(plan["contact_url_name"]),
    )
