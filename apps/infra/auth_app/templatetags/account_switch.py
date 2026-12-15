"""``{% linked_accounts_for user as linked %}`` for the header menu's switcher."""

from django import template

from apps.infra.auth_app.account_switching.service import linked_accounts

register = template.Library()


@register.simple_tag
def linked_accounts_for(user):
    """The accounts ``user`` may switch to (empty for a signed-out visitor)."""
    return linked_accounts(user)
