"""Sign a staff user into a test client with a completed MFA step.

Staff browser sessions are held on enrolment / MFA re-authentication until the
session carries allauth's ``"mfa"`` authentication record
(apps/infra/auth_app/mfa_policy.py). Tests whose subject is some OTHER staff
feature use :func:`force_login_with_mfa` instead of ``client.force_login`` so
they exercise that feature, not the MFA gate. The gate itself is covered by
tests/apps/auth_app/test_staff_totp_mfa.py, which goes through the real TOTP
and recovery-code verifiers.

The record is written with allauth's own writer, the one its verifiers call,
and the user gets a real TOTP device, so the session is in exactly the state a
completed sign-in leaves.
"""

from __future__ import annotations

from django.http import HttpRequest


def force_login_with_mfa(client, user) -> None:
    """``client.force_login(user)`` plus an enrolled device and MFA record."""
    from allauth.account.internal.flows.login import record_authentication
    from allauth.mfa.models import Authenticator
    from allauth.mfa.totp.internal.auth import TOTP, generate_totp_secret

    client.force_login(user)
    if not Authenticator.objects.filter(
        user_id=user.pk, type=Authenticator.Type.TOTP
    ).exists():
        TOTP.activate(user, generate_totp_secret())
    request = HttpRequest()
    request.session = client.session
    record_authentication(request, user, "mfa", type=Authenticator.Type.TOTP)
    request.session.save()
