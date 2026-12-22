"""``{% kept_turn_records user as kept %}`` for the account deletion pages."""

from django import template

from apps.infra.llm_app.turn_retention import kept_after_deletion

register = template.Library()


@register.simple_tag
def kept_turn_records(user) -> str:
    """The sentence on records that outlive the account; "" when there are none."""
    return kept_after_deletion(user)


# EOF
