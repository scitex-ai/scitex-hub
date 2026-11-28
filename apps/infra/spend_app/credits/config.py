"""Typed view of ``settings.CREDITS``. Every amount there is an operator placeholder."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings

#: Shown wherever a placeholder amount is displayed to staff.
PLACEHOLDER_NOTE = "placeholder — operator to confirm"


@dataclass(frozen=True)
class CreditPack:
    id: str
    credit_usd: Decimal
    price_usd: Decimal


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


def promotion_mode() -> str:
    mode = (_raw().get("promotion_mode") or "shadow").strip()
    if mode not in ("shadow", "enforce"):
        raise ValueError(
            f"SCITEX_HUB_CREDITS_PROMOTION_MODE must be shadow or enforce, not {mode!r}"
        )
    return mode


def operation_fee_usd(operation_id: str) -> Decimal:
    return _dec((_raw().get("operation_fees_usd") or {}).get(operation_id or ""), "0")


def purchases_enabled() -> bool:
    """Feature flag (default OFF) AND a Stripe TEST key: never a live charge."""
    if not _raw().get("purchases_enabled"):
        return False
    from apps.infra.public_app.services.billing_provider import key_environment

    return key_environment(getattr(settings, "STRIPE_SECRET_KEY", "")) == "test"


def packs() -> list[CreditPack]:
    return [
        CreditPack(
            id=str(row["id"]),
            credit_usd=_dec(row["credit_usd"]),
            price_usd=_dec(row["price_usd"]),
        )
        for row in (_raw().get("packs") or [])
    ]


def pack(pack_id: str) -> CreditPack | None:
    return next((p for p in packs() if p.id == pack_id), None)


__all__ = [
    "CreditPack",
    "PLACEHOLDER_NOTE",
    "free_monthly_grant_usd",
    "operation_fee_usd",
    "pack",
    "packs",
    "promotion_budget_usd",
    "promotion_mode",
    "purchases_enabled",
]
