"""``{% get_cloud_plan as cloud_plan %}``: the plan story for any template.

The single read path from templates to ``settings.CLOUD_PLAN`` (through
:func:`apps.infra.public_app.plan_facts.plan_facts`). A template that talks
about the plan, an allowance or payment loads this instead of writing the
words or numbers itself.
"""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django import template

from apps.infra.public_app.plan_facts import plan_facts

register = template.Library()


@register.simple_tag(takes_context=True)
def get_cloud_plan(context):
    request = context.get("request")
    user = getattr(request, "user", None) if request is not None else None
    return plan_facts(user)


@register.simple_tag(takes_context=True)
def get_academic_check(context, value=None):
    """The Academic-plan eligibility check for the check UI.

    ``value`` is an address the visitor typed (pricing page, no-JS form);
    without one, a signed-in account's own email is checked. Returns a dict:
    ``plan`` (the Academic plan's name), ``answer`` (``Eligibility`` or None),
    ``own`` (the answer is for the account's own email), ``verified``,
    ``pending`` (an open review request).
    """
    from apps.infra.public_app import academic_eligibility as rules

    request = context.get("request")
    user = getattr(request, "user", None) if request is not None else None
    signed_in = bool(user is not None and getattr(user, "is_authenticated", False))
    value = (value or "").strip()
    own = not value and signed_in
    if own:
        value = user.email or ""
    return {
        "plan": rules.academic_plan_name(),
        "answer": rules.check(value) if value else None,
        "value": value,
        "own": own,
        "signed_in": signed_in,
        "verified": rules.email_verified(user) if own else False,
        "pending": rules.pending_review(user) if signed_in else None,
    }


@register.simple_tag
def calls_use_credit() -> str:
    """What an API call costs, in one sentence (``credits.in_words``)."""
    from apps.infra.spend_app.credits.in_words import CALLS_USE_CREDIT

    return str(CALLS_USE_CREDIT)


@register.simple_tag
def cap_comes_on_top() -> str:
    """What the monthly cap limits, and what it does not (``credits.in_words``)."""
    from apps.infra.spend_app.credits.in_words import CAP_COMES_ON_TOP

    return str(CAP_COMES_ON_TOP)


_CENT = Decimal("0.01")


@register.filter
def usd(value) -> str:
    """A dollar amount as Billing and Spend show it: two decimals, always.

    ``$1.00``, ``−$0.50``; a non-zero amount under one cent reads ``<$0.01``
    rather than a misleading ``$0.00`` (per-call usage is often that small).
    Empty for ``None``. The exact amounts stay in the ledger and the export.
    """
    if value is None or value == "":
        return ""
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return ""
    if amount and abs(amount) < _CENT:
        return "<$0.01" if amount > 0 else "−<$0.01"
    rounded = amount.quantize(_CENT, rounding=ROUND_HALF_UP)
    sign = "−" if rounded < 0 else ""
    return f"{sign}${abs(rounded):,.2f}"
