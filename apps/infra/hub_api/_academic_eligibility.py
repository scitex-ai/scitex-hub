"""``hub/academic-eligibilities``: does an email domain qualify for the Academic plan?

* ``GET /api/v1/hub/academic-eligibilities/{id}`` — ``id`` is a domain
  (``u-tokyo.ac.jp``) or a whole address (only its domain is used and
  returned). Public and read-only: no key needed, limited per IP address like
  every keyless call (``SCITEX_API_RATE_BUCKETS["public"]``).

The answer is the one the pricing page, the Billing upgrade and the Academic
checkout use (``public_app.academic_eligibility``): ``eligible``,
``not_eligible`` or ``unknown``. ``unknown`` means a person can ask for a
manual review on the web Billing page (``review_url``). Checkout additionally
needs the account's email to be verified, which this read cannot know.

Reading it costs nothing (``credits.meter.UNBOOKED_OPERATIONS``).
"""

from __future__ import annotations

from django.urls import reverse
from scitex_sdk.app.api_ops import ApiOperation

_H = __name__

OPERATIONS = (
    ApiOperation(
        "hub",
        "academic-eligibilities",
        "get",
        f"{_H}:get_academic_eligibility",
        summary=(
            "Whether an email domain qualifies for the Academic plan: eligible, "
            "not_eligible, or unknown (ask for a manual review). The id is a "
            "domain or an email address; only the domain is used"
        ),
        public=True,
    ),
)


def serialize(answer, request=None) -> dict:
    from apps.infra.public_app import academic_eligibility as rules

    entry = rules.academic_plan_entry() or {}
    review = reverse("accounts_app:billing") + "#academic-eligibility"
    return {
        "id": answer.domain,
        **answer.as_dict(),
        "plan": {
            "id": entry.get("id"),
            "name": rules.academic_plan_name() or None,
            "pricing_id": entry.get("catalog_id"),
        },
        # Checkout needs this too; it is a property of the account, not the domain.
        "requires_verified_email": True,
        "review_url": (
            (request.build_absolute_uri(review) if request else review)
            if answer.status == rules.UNKNOWN
            else None
        ),
    }


def get_academic_eligibility(call) -> dict:
    from apps.infra.public_app import academic_eligibility as rules

    return serialize(rules.check(call.id or ""), call.request)
