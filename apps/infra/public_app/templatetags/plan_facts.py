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
