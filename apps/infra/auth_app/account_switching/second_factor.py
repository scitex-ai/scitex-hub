"""The second factor an account may have, as seen by account switching.

The hub's two-factor support is allauth.mfa. When that app is not installed,
no account has a second factor and nothing here is asked for. When it is
installed, an account with any authenticator must also give a current TOTP
code. An account that has passkeys but no TOTP app gives one of its recovery
codes instead (it is used up): these forms cannot run a passkey dialog for
another account. Staff always have the TOTP app (auth_app.mfa_policy).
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
    """Is ``code`` a current TOTP code of ``user``?

    Without a TOTP app: is it one of the unused recovery codes?
    """
    code = (code or "").strip()
    if not code or not _mfa_installed():
        return False
    from allauth.mfa.models import Authenticator

    owned = Authenticator.objects.filter(user_id=user.pk)
    authenticator = (
        owned.filter(type=Authenticator.Type.TOTP).first()
        or owned.filter(type=Authenticator.Type.RECOVERY_CODES).first()
    )
    if authenticator is None:
        return False
    return authenticator.wrap().validate_code(code)
