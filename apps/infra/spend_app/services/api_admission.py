"""The Hub's admission of an /api/v1 call (``SCITEX_API_ADMISSION``).

scitex-sdk classes every call before its handler runs
(``scitex_sdk.app.api_tier.TierDecision``: priority class, payer, public-tier
entry) and asks the host whether it may run. This is the Hub's answer, and it
knows nothing about any leaf:

* **Rated to the caller** (``payer == "caller"``) and not light: the prepaid
  credit gate (``spend_app.credits.gate.require_credit``). An empty balance is
  402 ``host.insufficient_credit`` with a top-up link. Light calls are not
  gated: API calls are not billed (pricing decision 11), only the compute they
  trigger, and a light call triggers next to none. They are still metered.
  On a plan whose overage is metered (``CLOUD_PLAN``), the zero balance does
  not stop the call: usage beyond it is billed up to the holder's monthly
  spend cap, and at the cap the call is refused (402
  ``host.spend_cap_reached``). The cap limits only what comes on top of the
  credit: while credit is left, calls run whatever the cap, also at a cap of
  zero. A call that was admitted runs to its end; what it costs beyond the
  credit and the cap is not charged (``overage_billing.close_period``). While a payment has failed (past due or
  restricted, ``services.dunning``) that overage is paused: the call runs
  only on remaining credit, else 402 ``host.payment_past_due``.
* **Sponsored** (``payer == "promotion"``, contract §12 API-K005): when the
  ``public_compute`` promotion budget is spent for the month, the call keeps
  running but in the ``public`` priority class (degraded, never refused,
  operator decision 2026-11-29). While promotion enforcement is off (shadow
  mode, API-K007) the would-be degradation is only logged.
* **The global free-usage cap** (``spend_app.credits.free_cap``), a backstop
  over all free usage: once the month's free usage reaches it, a call that
  would add to it is refused (429 ``host.free_budget_exhausted``, retryable
  at the next UTC month). That is a sponsored or anonymous call, or a gated
  call of a member without purchased credit. Light member calls (reading
  one's own bill) and callers with purchased credit are unaffected.

The meter (``SCITEX_API_METER``, the credit ledger) books every call after it
ran; this module never writes the ledger.
"""

from __future__ import annotations

import dataclasses
import logging

from scitex_sdk.app.api_exec import ApiProblem

from apps.infra.spend_app.credits import free_cap, gate, ledger, plan, promotion
from apps.infra.spend_app.services import anon_compile, policy, spend_cap
from apps.infra.spend_app.services.gate import standing_for as gate_standing

logger = logging.getLogger(__name__)

SPONSORED_KIND = "public_compute"
#: A metered plan whose payment failed: overage paused (dunning).
PAYMENT_PAST_DUE = "host.payment_past_due"
#: Cost classes whose calls need credit before they run.
GATED_COSTS = ("standard", "heavy")


class ApiAdmission:
    """``admit(decision, op, caller, request) -> TierDecision | None``."""

    def admit(self, decision, op, caller, request):
        if anon_compile.covers(op.operation_id):
            # The anonymous compile pool: anonymous callers within its caps
            # stay sponsored; a member is re-rated to their own credit. The
            # pool's own refusals (flag off, ceiling, per-IP) come first; a
            # slot it reserved is freed again if the free-usage cap refuses.
            decision = anon_compile.admit(decision, op, caller) or decision
            try:
                self._check_free_cap(decision, op, caller)
            except ApiProblem:
                if anon_compile.is_anonymous(caller):
                    anon_compile.release(decision.rate_key or "ip:unknown")
                raise
            if decision.payer == "caller" and op.compute_cost in GATED_COSTS:
                self._require_credit(caller, op)
            return decision
        self._check_free_cap(decision, op, caller)
        if decision.sponsored:
            return self._sponsored(decision, op)
        if decision.payer == "caller" and op.compute_cost in GATED_COSTS:
            self._require_credit(caller, op)
        return None

    @staticmethod
    def _adds_free_usage(decision, op, caller) -> bool:
        """Whether the call would be paid by SciTeX (promotion or free grant)."""
        if decision.sponsored:
            return True
        if anon_compile.is_anonymous(caller):
            # An unsponsored anonymous call (an always-public read such as
            # the price list) is booked to nobody; the compile pool is.
            return anon_compile.covers(op.operation_id)
        if op.compute_cost not in GATED_COSTS:
            return False
        return not ledger.has_paid_credit(getattr(caller, "user", None))

    @classmethod
    def _check_free_cap(cls, decision, op, caller) -> None:
        if not cls._adds_free_usage(decision, op, caller):
            return
        if not free_cap.free_cap_reached():
            return
        raise ApiProblem(
            429,
            free_cap.CODE,
            free_cap.refusal_detail(),
            retryable=True,
            headers={"Retry-After": str(free_cap.seconds_to_reset())},
            extra={"link": gate.top_up_url(), "resets_at": free_cap.resets_at_text()},
        )

    @staticmethod
    def _require_credit(caller, op) -> None:
        user = getattr(caller, "user", None)
        if (
            user is not None
            and getattr(user, "pk", None)
            and plan.overage_metered(user)
        ):
            if gate_standing(user) is policy.Standing.GOOD:
                ApiAdmission._require_under_spend_cap(user)
                return
            # A payment failed: usage beyond the included credit is paused
            # until it is settled. Calls the remaining credit covers still run.
            ApiAdmission._require_balance_while_unpaid(caller, op)
            return
        try:
            gate.require_credit(
                caller.user,
                token_id=caller.token_id or "",
                operation_id=op.operation_id,
            )
        except gate.InsufficientCredit as exc:
            raise ApiProblem(
                exc.http_status,
                exc.code,
                exc.detail,
                extra={"link": exc.link},
            ) from None

    @staticmethod
    def _require_balance_while_unpaid(caller, op) -> None:
        try:
            gate.require_credit(
                caller.user,
                token_id=caller.token_id or "",
                operation_id=op.operation_id,
            )
        except gate.InsufficientCredit:
            from apps.infra.spend_app.services.gate import billing_url

            raise ApiProblem(
                402,
                PAYMENT_PAST_DUE,
                "Your last payment did not go through, so usage beyond the "
                "included credit is paused. Update your card in Billing to "
                "continue; nothing is deleted.",
                extra={"link": billing_url()},
            ) from None

    @staticmethod
    def _require_under_spend_cap(user) -> None:
        """A metered plan runs past its balance, up to the holder's monthly cap."""
        if not spend_cap.cap_reached(user):
            return
        overage, cap = spend_cap.api_overage(user)
        from apps.infra.spend_app.services.gate import spend_settings_url

        raise ApiProblem(
            402,
            "host.spend_cap_reached",
            f"Your credit is used up, and your monthly spend cap of ${cap:.2f} for "
            f"usage on top of it is reached (${overage:.2f} this month). Raise the cap "
            "or add credit to continue.",
            extra={"link": spend_settings_url(), "cap_usd": str(cap)},
        )

    @staticmethod
    def _sponsored(decision, op):
        if not promotion.promotion_budget_exhausted(kind=SPONSORED_KIND):
            return None
        if decision.priority_class == "public":
            return None
        if not promotion.promotion_enforced():
            logger.warning(
                "api-admission[shadow]: would degrade %s from %s to public "
                "(public_compute promotion budget exhausted)",
                op.operation_id,
                decision.priority_class,
            )
            return None
        return dataclasses.replace(decision, priority_class="public")


__all__ = ["ApiAdmission", "GATED_COSTS", "SPONSORED_KIND"]
