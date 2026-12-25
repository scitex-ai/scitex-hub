"""allauth's passkey forms, with the page origin checked exactly.

python-fido2 accepts an answer from the relying party's host and from every
subdomain of it. The Hub accepts its own address only, and never an answer
given inside another site's frame. These four forms are the only ways a
passkey answer enters the Hub (``MFA_FORMS``).
"""

from __future__ import annotations

import struct

from allauth.mfa.adapter import get_adapter
from allauth.mfa.webauthn import forms as allauth_forms
from allauth.mfa.webauthn.internal import auth
from django.core.exceptions import ValidationError

from .site import passkey_origin

#: What python-fido2 raises while parsing an answer that is not one.
_MALFORMED = (
    AttributeError,
    IndexError,
    KeyError,
    TypeError,
    ValueError,
    ValidationError,
    struct.error,
)


def _refused() -> ValidationError:
    return get_adapter().validation_error("passkey_refused")


def _require_own_origin(parse, credential) -> None:
    try:
        client_data = parse(credential).response.client_data
    except _MALFORMED:
        raise _refused() from None
    if (
        client_data.origin != passkey_origin()
        or client_data.cross_origin
        or client_data.top_origin is not None
    ):
        raise _refused()


class AddPasskeyForm(allauth_forms.SignupWebAuthnForm):
    """Name + new passkey.

    Built on allauth's form without the "passwordless" choice: the Hub creates
    only passkeys that sign in on their own, never a plain security key.
    """

    def clean_credential(self) -> dict:
        credential = self.cleaned_data["credential"]
        _require_own_origin(auth.parse_registration_response, credential)
        return credential

    def clean(self) -> dict:
        try:
            return super().clean()
        except ValidationError:
            raise _refused() from None


class _PasskeyAnswer:
    """Mixin for the three forms that take a signed answer."""

    def clean_credential(self):
        credential = self.cleaned_data["credential"]
        _require_own_origin(auth.parse_authentication_response, credential)
        try:
            return super().clean_credential()
        except ValidationError as error:
            if getattr(error, "code", None) == "too_many_login_attempts":
                raise
            raise _refused() from None


class SignInPasskeyForm(_PasskeyAnswer, allauth_forms.LoginWebAuthnForm):
    def clean_credential(self):
        authenticator = super().clean_credential()
        # Before anything is recorded in the session for this account.
        if not authenticator.user.is_active:
            raise _refused()
        return authenticator


class SecondFactorPasskeyForm(_PasskeyAnswer, allauth_forms.AuthenticateWebAuthnForm):
    pass


class ReauthenticatePasskeyForm(
    _PasskeyAnswer, allauth_forms.ReauthenticateWebAuthnForm
):
    pass
