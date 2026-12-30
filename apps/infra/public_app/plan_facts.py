"""The SciTeX Cloud plans, from ONE place (settings.CLOUD_PLAN).

Operator decision 2026-12-04, revised for the beta 2026-12-15: a FREE plan
plus two MONTHLY plans, Academic and General, that differ only in price and
eligibility (card required, included usage credit, first month free, cancel
anytime, usage beyond the included credit metered up to a user-set cap). Card
payment is not live yet, so subscribing is "coming soon". Every surface that talks about the plans — landing, signup,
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

A PAID plan's terms (price, included storage and credit, trial, card, spend
cap) come from its row in ``data/pricing.json`` — the one place prices live —
which ``CLOUD_PLAN["plans"]`` cites by ``catalog_id``; an amount missing there
is "to be announced" (``Plan.*_tba``). A paid plan is ``coming_soon`` until
``SUBSCRIPTIONS_ENABLED``. The Free plan's global monthly budget is
``CREDITS["free_usage_cap_usd"]`` (enforced at API admission) and its keyless
API allowance is ``SCITEX_API_RATE_BUCKETS["public"]`` (the rate limiter's).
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
    card_required: bool = False
    spend_cap_default_usd: Decimal | None = None
    spend_cap_max_usd: Decimal | None = None
    #: A paid plan whose subscribing is not live yet (SUBSCRIPTIONS_ENABLED off).
    coming_soon: bool = False
    #: Who may take the plan ("" = everyone), from the catalogue row.
    eligibility: str = ""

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
    def terms_text(self) -> str:
        from .pricing_attributes import terms_sentence

        return terms_sentence(
            card=self.card_required,
            trial_days=self.trial_days,
            cancel_anytime=self.cancel_anytime,
            coming_soon=self.coming_soon,
        )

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

    @property
    def has_spend_cap(self) -> bool:
        return bool(self.spend_cap_max_usd)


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


#: The operation a web search with OUR key is charged under (uid 3657).
SEARCH_OPERATION = "web.searches.create"


def _operation_fee_usd(operation: str) -> Decimal | None:
    fees = (getattr(settings, "CREDITS", {}) or {}).get("operation_fees_usd") or {}
    fee = fees.get(operation)
    return None if fee in (None, "") else Decimal(str(fee))


def compile_fee_usd() -> Decimal | None:
    return _operation_fee_usd(COMPILE_OPERATION)


def search_fee_usd() -> Decimal | None:
    return _operation_fee_usd(SEARCH_OPERATION)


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
    search_fee_usd: Decimal | None = None
    #: Global monthly budget for ALL free usage (CREDITS["free_usage_cap_usd"],
    #: the figure the API admission gate enforces). None = not configured.
    free_usage_cap_usd: Decimal | None = None
    #: Keyless API allowance per IP address (the enforced rate buckets).
    anonymous_api_limits: tuple[KeylessLimit, ...] = ()

    @property
    def packs_credit_equals_price(self) -> bool:
        """Every pack gives credit equal to its price (state it once)."""
        return all(p.credit_equals_price for p in self.packs)

    @property
    def compile_fee_text(self) -> str:
        return "" if self.compile_fee_usd is None else usd_text(self.compile_fee_usd)

    @property
    def search_fee_text(self) -> str:
        return "" if self.search_fee_usd is None else usd_text(self.search_fee_usd)

    @property
    def free(self) -> Plan:
        return self.plan("free")

    @property
    def paid(self) -> tuple[Plan, ...]:
        """The monthly plans (Academic, General), in display order."""
        return tuple(p for p in self.plans if not p.is_free)

    @property
    def paid_terms(self) -> Plan:
        """The paid plans' shared terms (card, trial, allowances, cap).

        Beta decision 2026-12-15: Academic and General differ only in price
        and eligibility, so pages state the shared terms once from here.
        """
        return self.paid[0]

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


def catalog_plan_names() -> dict[str, str]:
    """``{catalog row id: plan name}`` for every plan that cites a pricing.json row.

    The (untranslated) names, for the catalogue overlay: a paid plan's row
    carries no name of its own, so Stripe, receipts and pages all print the
    CLOUD_PLAN name.
    """
    return {
        entry["catalog_id"]: entry["name"]
        for entry in _cloud_plan().get("plans") or ()
        if entry.get("catalog_id")
    }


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


def _catalogue_row(row_id: str) -> dict:
    """A plan's row in data/pricing.json — where every plan PRICE lives."""
    from .pricing import load_pricing

    for row in load_pricing()["published_prices"]:
        if row.get("id") == row_id:
            return row
    raise RuntimeError(
        f"CLOUD_PLAN cites catalogue row {row_id!r}, which pricing.json does "
        "not have. Fix the reference; a plan without its row has no price."
    )


def _catalogue_terms(row_id: str) -> dict:
    """The Plan fields a paid catalogue row states (price, allowances, cap)."""
    row = _catalogue_row(row_id)
    attrs = row.get("attributes") or {}
    cap = attrs.get("spend_cap") or {}
    capped = bool(cap.get("max_usd"))
    return {
        "price_usd_month": _dec(row.get("amount")),
        "storage_gb": (attrs.get("included_storage") or {}).get("amount"),
        "included_credit_usd": _dec(
            (attrs.get("included_compute_credit") or {}).get("amount")
        ),
        "trial_days": int((attrs.get("free_trial") or {}).get("days") or 0),
        "cancel_anytime": bool(attrs.get("cancel_anytime")),
        "overage": attrs.get("overage", "none"),
        "card_required": bool(attrs.get("card_required")),
        "spend_cap_default_usd": _dec(cap.get("default_usd")) if capped else None,
        "spend_cap_max_usd": _dec(cap.get("max_usd")) if capped else None,
        "eligibility": attrs.get("eligibility", ""),
    }


def _plans(
    entries, *, free_storage: int, free_credit: Decimal, subscriptions: bool
) -> tuple[Plan, ...]:
    plans = []
    for entry in entries:
        is_free = entry["id"] == "free"
        if is_free:
            # The Free plan's allowances are the enforced ones, never a second
            # copy in CLOUD_PLAN or the catalogue.
            terms = {
                "price_usd_month": Decimal(0),
                "storage_gb": free_storage,
                "included_credit_usd": free_credit,
                "trial_days": 0,
                "cancel_anytime": bool(entry.get("cancel_anytime")),
                "overage": entry.get("overage", "none"),
                "card_required": False,
            }
        else:
            # A paid plan's terms are its catalogue row's: one place for prices.
            terms = _catalogue_terms(entry["catalog_id"])
        plans.append(
            Plan(
                id=entry["id"],
                name=gettext(entry["name"]),
                coming_soon=not is_free and not subscriptions,
                **terms,
            )
        )
    return tuple(plans)


def free_usage_cap_usd() -> Decimal | None:
    """The global monthly budget for all free usage (CREDITS, enforced at API
    admission). None when the deployment sets none."""
    value = (getattr(settings, "CREDITS", {}) or {}).get("free_usage_cap_usd")
    return None if value in (None, "") else Decimal(str(value))


#: The windows a keyless (anonymous) API bucket may set, in display order.
_KEYLESS_WINDOWS = ("per_minute", "per_hour", "per_day")


@dataclass(frozen=True)
class KeylessLimit:
    """One keyless API allowance per client IP address: ``calls`` per ``window``."""

    calls: int
    window: str  # one of _KEYLESS_WINDOWS


def anonymous_api_limits() -> tuple[KeylessLimit, ...]:
    """The keyless API allowance per IP address, read from the setting the API
    rate limiter ENFORCES (``SCITEX_API_RATE_BUCKETS["public"]``), never a
    second copy: the pages state exactly what a caller without a key gets."""
    bucket = (getattr(settings, "SCITEX_API_RATE_BUCKETS", {}) or {}).get(
        "public"
    ) or {}
    return tuple(
        KeylessLimit(calls=int(bucket[w]), window=w)
        for w in _KEYLESS_WINDOWS
        if bucket.get(w)
    )


def current_plan_id(user) -> str:
    """The CLOUD_PLAN plan id (``free`` / ``academic`` / ``general``) ``user`` is on.

    A provider-confirmed paid subscription decides it (``catalog.plan_id_for``),
    mapped through each plan's ``catalog_id``; anything else is the Free plan.
    """
    from apps.infra.spend_app.services import catalog

    pricing_id = catalog.plan_id_for(user)
    for entry in _cloud_plan().get("plans") or ():
        if entry.get("catalog_id") and entry["catalog_id"] == pricing_id:
            return entry["id"]
    return _cloud_plan()["id"]


def plan_facts(user=None) -> PlanFacts:
    from django.urls import reverse

    from apps.infra.public_app.services.billing_provider import subscriptions_enabled
    from apps.infra.spend_app.credits import config as credits

    plan = _cloud_plan()
    storage = free_storage_gb(user)
    credit = credits.free_monthly_grant_usd()
    subscriptions = subscriptions_enabled()
    plans = _plans(
        plan.get("plans") or (),
        free_storage=storage,
        free_credit=credit,
        subscriptions=subscriptions,
    )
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
        subscriptions=subscriptions,
        contact_url=reverse(plan["contact_url_name"]),
        plans=plans,
        packs=credit_packs(),
        compile_fee_usd=compile_fee_usd(),
        search_fee_usd=search_fee_usd(),
        free_usage_cap_usd=free_usage_cap_usd(),
        anonymous_api_limits=anonymous_api_limits(),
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
            "card_required": p.card_required,
            "spend_cap_default_usd": num(p.spend_cap_default_usd),
            "spend_cap_max_usd": num(p.spend_cap_max_usd),
            "subscribe_live": p.is_free or facts.subscriptions,
        }
        for p in facts.plans
    ]
