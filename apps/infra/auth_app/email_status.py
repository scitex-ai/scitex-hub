"""Whether a signed-in account's own email address has been proven.

One answer for every surface that gates on it (the funded chat allowance, the
agent panel's error, the profile page's "verify your email" prompt), so they
cannot disagree about the same person.

An address counts as proven when the account holds either record the hub
writes on proof: a ``VerifiedEmail`` (account linking, sign-in providers) or a
verified ``EmailVerification`` for that exact address (signup code, email
change code).
"""

from __future__ import annotations


def has_verified_email(user) -> bool:
    """True when ``user`` is a real, active account whose email is proven."""
    if (
        not user
        or not getattr(user, "is_authenticated", False)
        or not user.is_active
        or not user.email
    ):
        return False
    from apps.infra.auth_app.account_linking.models import VerifiedEmail
    from apps.infra.auth_app.models import EmailVerification

    email = user.email.strip().lower()
    return (
        VerifiedEmail.objects.filter(user=user, email__iexact=email).exists()
        or EmailVerification.objects.filter(
            user=user, email__iexact=email, is_verified=True
        ).exists()
    )
