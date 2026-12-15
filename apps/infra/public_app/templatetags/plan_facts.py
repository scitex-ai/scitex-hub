"""``{% get_cloud_plan as cloud_plan %}``: the plan story for any template.

The single read path from templates to ``settings.CLOUD_PLAN`` (through
:func:`apps.infra.public_app.plan_facts.plan_facts`). A template that talks
about the plan, an allowance or payment loads this instead of writing the
words or numbers itself.
"""

from django import template

from apps.infra.public_app.plan_facts import plan_facts

register = template.Library()


@register.simple_tag(takes_context=True)
def get_cloud_plan(context):
    request = context.get("request")
    user = getattr(request, "user", None) if request is not None else None
    return plan_facts(user)
