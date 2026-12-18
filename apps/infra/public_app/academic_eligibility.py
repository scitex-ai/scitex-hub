"""Does an email address qualify for the Academic monthly plan? One answer, everywhere.

The rule is DATA (``data/academic_domains.json``): academic namespaces
(``edu``, ``ac.<cc>``, ``edu.<cc>``), an allowlist of research institutions,
and personal mailbox providers. Staff decisions on manual-review requests
(:class:`~apps.infra.public_app.eligibility_models.AcademicReviewRequest`)
apply on top of it for their domain. Every surface asks this module: the
pricing page and Billing upgrade (the check UI), the Academic checkout
(:func:`require_for_plan`, server-side) and the API
(``hub.academic-eligibilities.get``).

Three answers:

* ``eligible``      the domain is academic, an allowlisted institution, or approved;
* ``not_eligible``  a personal mailbox provider, a rejected domain, or not an email;
* ``unknown``       nothing says either way: the account holder may ask for a
                    manual review.

Which plan needs it is ``settings.CLOUD_PLAN``: the plan entry whose
``"eligibility"`` is ``"academic_email"``. Checkout additionally requires the
account's email to be verified, so the address is one the user controls.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.utils.translation import gettext

DATA_PATH = Path(__file__).resolve().parent / "data" / "academic_domains.json"

ELIGIBLE = "eligible"
NOT_ELIGIBLE = "not_eligible"
UNKNOWN = "unknown"
STATUSES = (ELIGIBLE, NOT_ELIGIBLE, UNKNOWN)

#: The CLOUD_PLAN ``eligibility`` value this module decides.
ACADEMIC_EMAIL = "academic_email"

# A hostname: dot-separated labels of letters, digits and inner hyphens.
_LABEL = r"(?!-)[a-z0-9-]{1,63}(?<!-)"
_DOMAIN_RE = re.compile(rf"^{_LABEL}(\.{_LABEL})+$")
_COUNTRY_CODE_RE = re.compile(r"^[a-z]{2}$")


@dataclass(frozen=True)
class Eligibility:
    """The answer for one domain. ``reason`` is a stable code; ``message`` is for people."""

    domain: str
    status: str
    reason: str

    @property
    def eligible(self) -> bool:
        return self.status == ELIGIBLE

    @property
    def message(self) -> str:
        return _messages()[self.reason]

    def as_dict(self) -> dict:
        return {
            "domain": self.domain,
            "status": self.status,
            "reason": self.reason,
            "message": self.message,
        }


def _messages() -> dict:
    return {
        "academic_domain": gettext(
            "This is a university or academic email domain: it qualifies for the Academic plan."
        ),
        "research_institution": gettext(
            "This is a recognised research institution: it qualifies for the Academic plan."
        ),
        "approved_by_review": gettext(
            "Our staff reviewed this domain: it qualifies for the Academic plan."
        ),
        "personal_provider": gettext(
            "Personal email addresses do not qualify. Use your university or institute email address."
        ),
        "rejected_by_review": gettext(
            "Our staff reviewed this domain: it does not qualify for the Academic plan."
        ),
        "invalid_email": gettext(
            "Enter an email address such as name@university.ac.jp."
        ),
        "unrecognised_domain": gettext(
            "We cannot tell from the domain alone. If it belongs to a university or research institution, request a manual review."
        ),
    }


@lru_cache(maxsize=1)
def _rules() -> dict:
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    return {
        "academic_suffixes": tuple(s.lower() for s in data["academic_suffixes"]),
        "research_institutions": frozenset(
            s.lower() for s in data["research_institutions"]
        ),
        "personal_providers": frozenset(s.lower() for s in data["personal_providers"]),
    }


def domain_of(value: str) -> str:
    """The lower-case domain of an email address (or of a bare domain); "" if neither."""
    value = (value or "").strip().lower().rstrip(".")
    if "@" in value:
        local, _, value = value.rpartition("@")
        if not local:
            return ""
    return value if _DOMAIN_RE.match(value) else ""


def _within(domain: str, entry: str) -> bool:
    return domain == entry or domain.endswith("." + entry)


def _academic_namespace(domain: str) -> bool:
    labels = domain.split(".")
    for suffix in _rules()["academic_suffixes"]:
        if suffix.endswith(".*"):
            # "<label>.*": that label directly under a two-letter country code.
            head = suffix[:-2]
            if (
                len(labels) >= 3
                and labels[-2] == head
                and _COUNTRY_CODE_RE.match(labels[-1])
            ):
                return True
        elif _within(domain, suffix):
            return True
    return False


def _reviewed(domain: str) -> str | None:
    """The latest staff decision on this domain (or a parent of it), if any."""
    from .eligibility_models import AcademicReviewRequest

    candidates = [".".join(domain.split(".")[i:]) for i in range(domain.count("."))]
    decided = (
        AcademicReviewRequest.objects.filter(
            domain__in=candidates,
            status__in=(
                AcademicReviewRequest.Status.APPROVED,
                AcademicReviewRequest.Status.REJECTED,
            ),
        )
        .order_by("-reviewed_at", "-created_at")
        .values_list("status", flat=True)
        .first()
    )
    return decided


def check(value: str) -> Eligibility:
    """The answer for an email address or a bare domain."""
    domain = domain_of(value)
    if not domain:
        return Eligibility("", NOT_ELIGIBLE, "invalid_email")
    rules = _rules()
    if any(_within(domain, p) for p in rules["personal_providers"]):
        return Eligibility(domain, NOT_ELIGIBLE, "personal_provider")
    decided = _reviewed(domain)
    if decided == "rejected":
        return Eligibility(domain, NOT_ELIGIBLE, "rejected_by_review")
    if _academic_namespace(domain):
        return Eligibility(domain, ELIGIBLE, "academic_domain")
    if any(_within(domain, r) for r in rules["research_institutions"]):
        return Eligibility(domain, ELIGIBLE, "research_institution")
    if decided == "approved":
        return Eligibility(domain, ELIGIBLE, "approved_by_review")
    return Eligibility(domain, UNKNOWN, "unrecognised_domain")


# ---------------------------------------------------------------- the plan
def academic_plan_entry() -> dict | None:
    """The CLOUD_PLAN entry that needs an academic email (``None`` if none does)."""
    for entry in (getattr(settings, "CLOUD_PLAN", {}) or {}).get("plans", ()):
        if entry.get("eligibility") == ACADEMIC_EMAIL:
            return entry
    return None


def plan_requires_academic_email(pricing_id: str) -> bool:
    entry = academic_plan_entry()
    return bool(entry and pricing_id and entry.get("catalog_id") == pricing_id)


def academic_plan_name() -> str:
    entry = academic_plan_entry()
    return gettext(entry["name"]) if entry else ""


def email_verified(user) -> bool:
    from apps.infra.spend_app.credits import grants

    return grants.is_email_verified(user)


def refusal_for(user, pricing_id: str) -> str | None:
    """Why ``user`` may not check out ``pricing_id``, or ``None`` when they may."""
    if not plan_requires_academic_email(pricing_id):
        return None
    plan = academic_plan_name()
    answer = check(getattr(user, "email", "") or "")
    if not answer.eligible:
        return gettext(
            "%(plan)s needs a university or research-institution email address. %(why)s"
        ) % {"plan": plan, "why": answer.message}
    if not email_verified(user):
        return gettext(
            "%(plan)s needs a verified email address. Verify your email address first."
        ) % {"plan": plan}
    return None


def require_for_plan(user, pricing_id: str) -> None:
    """Refuse checkout of the Academic plan unless the account's email qualifies.

    Server-side and provider-neutral: every path that starts a paid plan
    (Stripe Checkout, the signup card step, a direct subscription) calls it.
    """
    from .services.billing_provider import BillingOperationRefused

    reason = refusal_for(user, pricing_id)
    if reason:
        raise BillingOperationRefused(reason)


def request_review(user, note: str = ""):
    """Record a manual-review request for the account's own email domain.

    Returns ``(request, created)``. Only an ``unknown`` domain can be
    reviewed; asking again while one is pending returns the open request.
    """
    from .eligibility_models import AcademicReviewRequest

    email = (getattr(user, "email", "") or "").strip()
    answer = check(email)
    if answer.status != UNKNOWN:
        raise ValueError(answer.message)
    return AcademicReviewRequest.objects.get_or_create(
        user=user,
        domain=answer.domain,
        status=AcademicReviewRequest.Status.PENDING,
        defaults={"email": email, "note": (note or "").strip()[:500]},
    )


def pending_review(user):
    from .eligibility_models import AcademicReviewRequest

    if not getattr(user, "is_authenticated", False):
        return None
    return (
        AcademicReviewRequest.objects.filter(
            user=user, status=AcademicReviewRequest.Status.PENDING
        )
        .order_by("-created_at")
        .first()
    )


__all__ = [
    "ELIGIBLE",
    "NOT_ELIGIBLE",
    "UNKNOWN",
    "Eligibility",
    "academic_plan_entry",
    "check",
    "domain_of",
    "plan_requires_academic_email",
    "refusal_for",
    "request_review",
    "require_for_plan",
]
