"""The Free plan's monthly credit grant.

Once per account per UTC month, idempotent by key ``grant:<user>:<YYYY-MM>``:

1. whatever is left of the previous grant EXPIRES (an ``expiry`` entry; unused
   credit does not roll over, as the catalog's beta policy says);
2. the new grant is added to the grant bucket.

Only an email-verified, active account on the Free plan receives a grant
(a monthly plan's included credit is granted per invoice: ``plan_grants``). Purchased credit is
never touched.
"""

from __future__ import annotations

import logging
from decimal import Decimal

from ..credit_models import CreditEntry
from . import config, ledger

logger = logging.getLogger("scitex")


def is_email_verified(user) -> bool:
    """The same rule the funded chat uses, plus a completed signup verification."""
    if (
        not user
        or not getattr(user, "is_active", False)
        or not getattr(user, "email", "")
    ):
        return False
    from apps.infra.auth_app.account_linking.models import VerifiedEmail
    from apps.infra.auth_app.models import EmailVerification, OnboardingState

    email = user.email.strip()
    return (
        VerifiedEmail.objects.filter(user=user, email__iexact=email).exists()
        or EmailVerification.objects.filter(
            user=user, email__iexact=email, is_verified=True
        ).exists()
        # OTP signup proves the address and leaves this row (onboarding.mark_verified).
        or OnboardingState.objects.filter(user=user).exists()
    )


def ensure_monthly_grant(user, *, period: str | None = None):
    """Grant this month's free credit if it has not been granted. Returns the entry or None."""
    if not is_email_verified(user):
        return None
    from .plan_grants import on_paid_plan

    if on_paid_plan(user):
        # A monthly plan includes its own credit, granted per billing period
        # (plan_grants.grant_for_invoice); the free grant would expire it.
        return None
    period = period or ledger.current_period()
    key = f"grant:{user.pk}:{period}"
    existing = CreditEntry.objects.filter(idempotency_key=key).first()
    if existing is not None:
        return existing
    amount = config.free_monthly_grant_usd()
    account = ledger.account_for(user)
    leftover = account.grant_balance_usd
    if leftover > 0:
        ledger.append(
            account,
            kind=CreditEntry.Kind.EXPIRY,
            idempotency_key=f"expiry:{user.pk}:{period}",
            grant_delta=-leftover,
            period=period,
            detail={"reason": "monthly grant expired"},
        )
    entry, _ = ledger.grant(
        user,
        Decimal(amount),
        idempotency_key=key,
        period=period,
        detail={"source": "free_monthly_grant", "amount_note": config.PLACEHOLDER_NOTE},
    )
    return entry


__all__ = ["ensure_monthly_grant", "is_email_verified"]
