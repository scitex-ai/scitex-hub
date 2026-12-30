"""Passkeys and two-factor sign-in, as the pages show them."""

from allauth.mfa.adapter import get_adapter
from allauth.mfa.models import Authenticator
from django import template

from apps.infra.auth_app.mfa_policy import mfa_required
from apps.infra.auth_app.passkeys.site import passkeys_available

register = template.Library()


@register.simple_tag(takes_context=True)
def passkeys_here(context) -> bool:
    """Can a visitor of this page use a passkey on its address?"""
    return passkeys_available(context["request"])


@register.simple_tag
def authenticator_entry(user) -> str:
    """How *user*'s entry is called in an authenticator app.

    Shown before the code is accepted, so an address keeps only its first letter
    and its domain: enough to tell two entries apart.
    """
    adapter = get_adapter()
    name, at, domain = adapter.get_totp_label(user).partition("@")
    shown = f"{name[:1]}•••@{domain}" if at else name
    return f"{adapter.get_totp_issuer()}: {shown}"


@register.inclusion_tag("auth_app/partials/sign_in_security.html", takes_context=True)
def sign_in_security(context):
    """The settings section: passkeys, authenticator app, recovery codes."""
    request = context["request"]
    by_type = {kind.value: [] for kind in Authenticator.Type}
    for row in Authenticator.objects.filter(user_id=request.user.pk).order_by(
        "created_at"
    ):
        by_type[row.type].append(row)
    recovery = by_type["recovery_codes"]
    return {
        "passkeys_offered": passkeys_available(request),
        "passkeys": by_type["webauthn"],
        "has_authenticator_app": bool(by_type["totp"]),
        "has_recovery_codes": bool(recovery),
        "recovery_codes_left": sum(
            len(row.wrap().get_unused_codes()) for row in recovery
        ),
        "app_required": mfa_required(request.user),
    }
