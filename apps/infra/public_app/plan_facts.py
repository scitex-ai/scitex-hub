"""The SciTeX Cloud plans, from ONE place (settings.CLOUD_PLAN).

Operator decision 2026-12-04: a small FREE plan plus ONE cheap MONTHLY plan
(included usage credit, first month free, cancel anytime, usage beyond the
included credit metered). Card payment is not live yet, so subscribing is
"coming soon". Every surface that talks about the plans — landing, signup,
pricing, Billing, Spend controls, the first-login welcome, the 特商法 pages and
``/api/me`` — reads :func:`plan_facts` (templates through
``{% load plan_facts %}{% get_cloud_plan as cloud_plan %}``, see
``templatetags/plan_facts.py``), so the copy cannot disagree with itself
again (cards hub-ux-pricing-story-inconsistent-20261204,
hub-ux-monthly-plan-model-20261204).

The FREE plan's allowances are read from the code that ENFORCES them, never
restated:

* ``storage_gb``  — the storage quota the upload gate enforces
  (``config/settings/quotas.py``; per-user overrides in ``UserQuota``);
* ``compute_credit_usd`` — the monthly free credit the ledger grants
  (``spend_app.credits.config.free_monthly_grant_usd``);
* ``payment_live`` — whether credit can actually be bought
  (``spend_app.credits.config.purchases_enabled``; False by default);
* ``subscriptions`` — whether subscribing is live
  (``SUBSCRIPTIONS_ENABLED``, off by operator direction).

The MONTHLY plan's amounts come from ``CLOUD_PLAN["plans"]``; an amount left as
``None`` is "to be announced" (``Plan.*_tba``).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings
from django.utils.translation import gettext


@dataclass(frozen=True)
class Plan:
    """One offered plan. ``None`` amounts are "to be announced"."""

    id: str
    name: str
    price_usd_month: Decimal | None
    storage_gb: int | None
    included_credit_usd: Decimal | None
    trial_days: int
    cancel_anytime: bool
    overage: str  # "prepaid" (paid from prepaid credit) | "metered" | "none"

    @property
    def is_free(self) -> bool:
        return self.price_usd_month is not None and self.price_usd_month == 0

    @property
    def price_tba(self) -> bool:
        return self.price_usd_month is None

    @property
    def storage_tba(self) -> bool:
        return self.storage_gb is None

    @property
    def credit_tba(self) -> bool:
        return self.included_credit_usd is None

    @property
    def first_month_free(self) -> bool:
        return self.trial_days >= 28

    @property
    def metered(self) -> bool:
        return self.overage == "metered"

    # Display strings: every surface renders these, so "to be announced" and
    # the number formats are written once.
    @property
    def price_text(self) -> str:
        if self.price_tba:
            return gettext("to be announced")
        if self.is_free:
            return gettext("free")
        return gettext("$%(usd)s per month") % {"usd": f"{self.price_usd_month:.2f}"}

    @property
    def storage_text(self) -> str:
        if self.storage_tba:
            return gettext("to be announced")
        return gettext("%(gb)s GB") % {"gb": self.storage_gb}

    @property
    def credit_text(self) -> str:
        if self.credit_tba:
            return gettext("to be announced")
        return f"${self.included_credit_usd:.2f}"


@dataclass(frozen=True)
class CreditPackFact:
    """A prepaid credit pack as pages state it (settings.CREDITS["packs"]).

    Packs are charged in USD, tax included (operator 2026-12-04, uid 431).
    """

    id: str
    credit_usd: Decimal
    price_usd: Decimal

    @property
    def price_text(self) -> str:
        return usd_text(self.price_usd)

    @property
    def credit_text(self) -> str:
        return usd_text(self.credit_usd)

    @property
    def credit_equals_price(self) -> bool:
        return self.credit_usd == self.price_usd


def usd_text(amount: Decimal) -> str:
    """``USD 3`` / ``USD 2.50``: whole dollars without cents, as the copy reads."""
    if amount == amount.to_integral_value():
        return f"USD {int(amount)}"
    return f"USD {amount:.2f}"


def credit_packs() -> tuple[CreditPackFact, ...]:
    """The packs from the ONE place they are set (settings.CREDITS["packs"])."""
    rows = (getattr(settings, "CREDITS", {}) or {}).get("packs") or ()
    return tuple(
        CreditPackFact(
            id=row["id"],
            credit_usd=Decimal(str(row["credit_usd"])),
            price_usd=Decimal(str(row["price_usd"])),
        )
        for row in rows
    )


#: The operation a PDF compile is charged under (settings.CREDITS fees).
COMPILE_OPERATION = "writer.compiles.create"


def compile_fee_usd() -> Decimal | None:
    fees = (getattr(settings, "CREDITS", {}) or {}).get("operation_fees_usd") or {}
    fee = fees.get(COMPILE_OPERATION)
    return None if fee in (None, "") else Decimal(str(fee))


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
    plans: tuple[Plan, ...] = ()
    packs: tuple[CreditPackFact, ...] = ()
    compile_fee_usd: Decimal | None = None

    @property
    def packs_credit_equals_price(self) -> bool:
        """Every pack gives credit equal to its price (state it once)."""
        return all(p.credit_equals_price for p in self.packs)

    @property
    def compile_fee_text(self) -> str:
        return "" if self.compile_fee_usd is None else usd_text(self.compile_fee_usd)

    @property
    def free(self) -> Plan:
        return self.plan("free")

    @property
    def monthly(self) -> Plan:
        return self.plan("monthly")

    def plan(self, plan_id: str) -> Plan:
        for plan in self.plans:
            if plan.id == plan_id:
                return plan
        raise KeyError(f"CLOUD_PLAN has no plan {plan_id!r}")


def _cloud_plan() -> dict:
    plan = getattr(settings, "CLOUD_PLAN", None)
    if not plan:
        raise RuntimeError(
            "settings.CLOUD_PLAN is missing; it is the single source of truth "
            "for the plan story (config/settings/settings_commerce.py)."
        )
    return plan


def current_plan_name() -> str:
    """The current plan's (untranslated) name, straight from CLOUD_PLAN.

    For the catalog overlay (``pricing._apply_plan_facts``), which cannot call
    :func:`plan_facts`: the free credit fallback reads the catalog itself.
    """
    plan = _cloud_plan()
    for entry in plan.get("plans") or ():
        if entry["id"] == plan["id"]:
            return entry["name"]
    raise RuntimeError(
        f"CLOUD_PLAN['id'] = {plan['id']!r} is not one of CLOUD_PLAN['plans']."
    )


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


def _dec(value) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _plans(entries, *, free_storage: int, free_credit: Decimal) -> tuple[Plan, ...]:
    plans = []
    for entry in entries:
        is_free = entry["id"] == "free"
        plans.append(
            Plan(
                id=entry["id"],
                name=gettext(entry["name"]),
                price_usd_month=_dec(entry.get("price_usd_month")),
                # The Free plan's allowances are the enforced ones, never a
                # second copy in CLOUD_PLAN.
                storage_gb=free_storage if is_free else entry.get("storage_gb"),
                included_credit_usd=(
                    free_credit if is_free else _dec(entry.get("included_credit_usd"))
                ),
                trial_days=int(entry.get("trial_days") or 0),
                cancel_anytime=bool(entry.get("cancel_anytime")),
                overage=entry.get("overage", "none"),
            )
        )
    return tuple(plans)


def plan_facts(user=None) -> PlanFacts:
    from django.urls import reverse

    from apps.infra.public_app.services.billing_provider import subscriptions_enabled
    from apps.infra.spend_app.credits import config as credits

    plan = _cloud_plan()
    storage = free_storage_gb(user)
    credit = credits.free_monthly_grant_usd()
    plans = _plans(plan.get("plans") or (), free_storage=storage, free_credit=credit)
    current = next((p for p in plans if p.id == plan["id"]), None)
    if current is None:
        raise RuntimeError(
            f"CLOUD_PLAN['id'] = {plan['id']!r} is not one of CLOUD_PLAN['plans']."
        )
    return PlanFacts(
        id=plan["id"],
        # The current plan's name, translated at call time (ja catalog).
        name=current.name,
        credit_model=plan["credit_model"],
        storage_gb=storage,
        compute_credit_usd=credit,
        payment_live=credits.purchases_enabled(),
        subscriptions=subscriptions_enabled(),
        contact_url=reverse(plan["contact_url_name"]),
        plans=plans,
        packs=credit_packs(),
        compile_fee_usd=compile_fee_usd(),
    )


def plans_payload(facts: PlanFacts) -> list[dict]:
    """The plans as JSON (``/api/me``): ``None`` = to be announced."""

    def num(value):
        return None if value is None else str(value)

    return [
        {
            "id": p.id,
            "name": p.name,
            "price_usd_month": num(p.price_usd_month),
            "storage_gb": p.storage_gb,
            "included_credit_usd": num(p.included_credit_usd),
            "trial_days": p.trial_days,
            "cancel_anytime": p.cancel_anytime,
            "overage": p.overage,
            "subscribe_live": p.is_free or facts.subscriptions,
        }
        for p in facts.plans
    ]
