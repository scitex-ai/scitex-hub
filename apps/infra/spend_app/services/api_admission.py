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
* **Sponsored** (``payer == "promotion"``, contract §12 API-K005): when the
  ``public_compute`` promotion budget is spent for the month, the call keeps
  running but in the ``public`` priority class (degraded, never refused,
  operator decision 2026-11-29). While promotion enforcement is off (shadow
  mode, API-K007) the would-be degradation is only logged.

The meter (``SCITEX_API_METER``, the credit ledger) books every call after it
ran; this module never writes the ledger.
"""

from __future__ import annotations

import dataclasses
import logging

from scitex_sdk.app.api_exec import ApiProblem

from apps.infra.spend_app.credits import gate, promotion
from apps.infra.spend_app.services import anon_compile

logger = logging.getLogger(__name__)

SPONSORED_KIND = "public_compute"
#: Cost classes whose calls need credit before they run.
GATED_COSTS = ("standard", "heavy")


class ApiAdmission:
    """``admit(decision, op, caller, request) -> TierDecision | None``."""

    def admit(self, decision, op, caller, request):
        if anon_compile.covers(op.operation_id):
            # The anonymous compile pool: anonymous callers within its caps
            # stay sponsored; a member is re-rated to their own credit.
            decision = anon_compile.admit(decision, op, caller) or decision
            if decision.payer == "caller" and op.compute_cost in GATED_COSTS:
                self._require_credit(caller, op)
            return decision
        if decision.sponsored:
            return self._sponsored(decision, op)
        if decision.payer == "caller" and op.compute_cost in GATED_COSTS:
            self._require_credit(caller, op)
        return None

    @staticmethod
    def _require_credit(caller, op) -> None:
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
