"""``{{ application|oauth_owner_label }}`` for the OAuth consent screen."""

from django import template

from apps.infra.auth_app.oauth_policy import application_owner_label

register = template.Library()


@register.filter
def oauth_owner_label(application):
    """``SciTeX``, the registering member's username, or "" (unknown)."""
    return application_owner_label(application)
