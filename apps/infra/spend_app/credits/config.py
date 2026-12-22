"""Typed view of ``settings.CREDITS``. Every amount there is an operator placeholder."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings

#: Shown wherever a placeholder amount is displayed to staff.
PLACEHOLDER_NOTE = "placeholder — operator to confirm"


#: Stripe's minimum charge per currency, in the currency's smallest unit
#: (https://docs.stripe.com/currencies#minimum-and-maximum-charge-amounts).
MINIMUM_CHARGE = {"jpy": 50, "usd": 50}

#: Defaults for the checkout-creation limits (card-testing defence,
#: https://docs.stripe.com/disputes/prevention/card-testing). Overridable
#: through ``settings.CREDITS["checkout_limits"]``.
DEFAULT_CHECKOUT_LIMITS = {"per_user_hour": 5, "per_user_day": 10, "per_ip_hour": 10}


@dataclass(frozen=True)
class CreditPack:
    """A credit pack: ``credit_usd`` of ledger credit for ``unit_amount`` of ``currency``.

    ``unit_amount`` is in the currency's smallest unit, as Stripe expects it:
    yen for JPY (a zero-decimal currency, https://docs.stripe.com/currencies),
    cents for USD.
    """

    id: str
    credit_usd: Decimal
    currency: str
    unit_amount: int

    @property
    def price_text(self) -> str:
        if self.currency == "jpy":
            return f"¥{self.unit_amount:,}"
        return f"${Decimal(self.unit_amount) / 100:.2f}"


def _pack_from_row(row: dict) -> CreditPack:
    """A pack row priced either ``price_jpy`` (integer yen) or ``price_usd``."""
    if row.get("price_jpy") not in (None, ""):
        currency, unit_amount = "jpy", int(str(row["price_jpy"]))
    else:
        currency = "usd"
        unit_amount = int((_dec(row["price_usd"]) * 100).to_integral_value())
    if unit_amount < MINIMUM_CHARGE[currency]:
        raise ValueError(
            f"credit pack {row.get('id')!r} costs {unit_amount} {currency}, below "
            f"Stripe's minimum charge of {MINIMUM_CHARGE[currency]}"
        )
    return CreditPack(
        id=str(row["id"]),
        credit_usd=_dec(row["credit_usd"]),
        currency=currency,
        unit_amount=unit_amount,
    )


def _raw() -> dict:
    return dict(getattr(settings, "CREDITS", {}) or {})


def _dec(value, default="0") -> Decimal:
    return Decimal(str(value if value not in (None, "") else default))


def free_monthly_grant_usd() -> Decimal:
    """The monthly grant; unset means the catalog's Free included credit."""
    configured = _raw().get("free_monthly_grant_usd")
    if configured not in (None, ""):
        return _dec(configured)
    from apps.infra.spend_app.services.catalog import FREE_PLAN_ID, plan_terms

    return plan_terms(FREE_PLAN_ID).included_compute_credit_usd


def promotion_budget_usd() -> Decimal:
    return _dec(_raw().get("promotion_budget_usd"), "0")


def free_usage_cap_usd() -> Decimal:
    """The global monthly cap on free usage (``credits.free_cap``); 0 refuses all."""
    return _dec(_raw().get("free_usage_cap_usd"), "40")


def promotion_mode() -> str:
    mode = (_raw().get("promotion_mode") or "shadow").strip()
    if mode not in ("shadow", "enforce"):
        raise ValueError(
            f"SCITEX_HUB_CREDITS_PROMOTION_MODE must be shadow or enforce, not {mode!r}"
        )
    return mode


def operation_fees() -> dict[str, Decimal]:
    """Every configured per-call fee, ``{operation_id: USD}``, unset ones left out."""
    raw = _raw().get("operation_fees_usd") or {}
    return {op: _dec(fee) for op, fee in raw.items() if fee not in (None, "")}


def operation_fee_usd(operation_id: str) -> Decimal:
    return operation_fees().get(operation_id or "", Decimal("0"))


def uses_own_key(operation_id: str, user_id) -> bool:
    """Whether this user's call ran on their own key to an outside service."""
    from django.utils.module_loading import import_string

    lookup = (_raw().get("own_key_operations") or {}).get(operation_id or "")
    return bool(lookup and user_id and import_string(lookup)(user_id))


def purchases_enabled() -> bool:
    """Feature flag (default OFF) AND a Stripe TEST key: never a live charge."""
    if not _raw().get("purchases_enabled"):
        return False
    from apps.infra.public_app.services.billing_provider import key_environment

    return key_environment(getattr(settings, "STRIPE_SECRET_KEY", "")) == "test"


def packs() -> list[CreditPack]:
    return [_pack_from_row(row) for row in (_raw().get("packs") or [])]


def checkout_limits() -> dict:
    """How many payment pages one account / one IP may open per hour and day."""
    return {**DEFAULT_CHECKOUT_LIMITS, **(_raw().get("checkout_limits") or {})}


def pack(pack_id: str) -> CreditPack | None:
    return next((p for p in packs() if p.id == pack_id), None)


__all__ = [
    "CreditPack",
    "PLACEHOLDER_NOTE",
    "checkout_limits",
    "free_monthly_grant_usd",
    "free_usage_cap_usd",
    "operation_fee_usd",
    "operation_fees",
    "pack",
    "packs",
    "promotion_budget_usd",
    "promotion_mode",
    "purchases_enabled",
]
