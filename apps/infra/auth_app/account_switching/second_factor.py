"""The second factor an account may have, as seen by account switching.

The hub's two-factor support is allauth.mfa. When that app is not installed,
no account has a second factor and nothing here is asked for. When it is
installed, an account with any authenticator must also give a current TOTP
code. An account whose only factor is one a form cannot carry (a security
key) is refused: failing closed is the only safe answer there.
"""

from __future__ import annotations

from django.apps import apps


def _mfa_installed() -> bool:
    return apps.is_installed("allauth.mfa")


def second_factor_required(user) -> bool:
    """Does signing in as ``user`` need a second factor?"""
    if not _mfa_installed():
        return False
    from allauth.mfa.models import Authenticator

    return Authenticator.objects.filter(
        user_id=user.pk,
        type__in=[Authenticator.Type.TOTP, Authenticator.Type.WEBAUTHN],
    ).exists()


def verify_second_factor(user, code: str) -> bool:
    """Is ``code`` a valid current TOTP code for ``user``?"""
    code = (code or "").strip()
    if not code or not _mfa_installed():
        return False
    from allauth.mfa.models import Authenticator
    from allauth.mfa.totp.internal.auth import TOTP

    authenticator = Authenticator.objects.filter(
        user_id=user.pk, type=Authenticator.Type.TOTP
    ).first()
    if authenticator is None:
        return False
    return TOTP(authenticator).validate_code(code)
