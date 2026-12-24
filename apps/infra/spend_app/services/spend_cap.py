"""Set an account's monthly spend cap: one implementation for the web page and the API.

The cap is the most the holder lets the account spend beyond what is
included each month (``SpendControl.monthly_cap_usd``; ``None`` = the plan's
default from the price catalog). A value outside ``[0, plan maximum]`` is
refused with :class:`ValueError`, whose message is shown to the holder.
"""

from __future__ import annotations

from decimal import Decimal

from django.db import transaction

from . import gate, policy


def set_monthly_cap(user, value: Decimal | None) -> gate.AccountStatus:
    """Store ``value`` (``None`` = plan default) and return the fresh status."""
    from ..models import BillingAccountEvent, SpendAlert, SpendControl

    terms = gate.effective_cap(user)[2]
    new = None if value is None else policy.clamp_cap(value, max_cap=terms.max_cap_usd)
    with transaction.atomic():
        row, _created = SpendControl.objects.select_for_update().get_or_create(
            user=user
        )
        before = row.monthly_cap_usd
        row.monthly_cap_usd = new
        row.save()
        BillingAccountEvent.objects.create(
            user=user,
            kind="cap_changed",
            detail={"from": str(before), "to": str(row.monthly_cap_usd)},
        )
    # Thresholds the NEW cap no longer crosses may fire again later this month,
    # and the 100 % grace window restarts if the cap is reached again.
    status = gate.account_status(user, fresh=True)
    SpendAlert.objects.filter(
        user=user,
        period=status.snapshot.period,
        threshold__gt=int(status.level),
    ).delete()
    return status


def api_overage(user) -> tuple[Decimal, Decimal]:
    """``(overage this month, cap)``: metered API usage beyond the balance vs the cap."""
    from ..credits import ledger

    cap = gate.effective_cap(user)[0]
    return ledger.overage_usd(user, period=ledger.current_period()), cap


def cap_reached(user) -> bool:
    """Whether the cap stops this account's calls now (``api_admission``).

    The cap limits what comes on top of the credit, so it stops nothing while
    credit is left, and nothing on a plan that ends with its balance: a free
    account has a cap of zero and was told that it had reached it.
    """
    from ..credits import ledger, plan

    if not plan.overage_metered(user) or ledger.balance(user).total_usd > 0:
        return False
    overage, cap = api_overage(user)
    return overage >= cap


__all__ = ["api_overage", "cap_reached", "set_monthly_cap"]
