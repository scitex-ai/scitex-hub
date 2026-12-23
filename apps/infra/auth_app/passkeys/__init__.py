"""Passkeys (fingerprint, face or screen lock), on top of allauth.mfa.webauthn.

allauth and python-fido2 run and verify the WebAuthn ceremony; no cryptography
lives here. This package holds only what is the Hub's own decision:

* ``site`` -- the one address passkeys belong to;
* ``adapter`` -- that address as the relying party, and the texts;
* ``forms`` -- the answer must come from exactly that address;
* ``views`` -- where each step starts and ends in the Hub's pages.

Every ceremony requires user verification (``MFA_WEBAUTHN_USER_VERIFICATION``):
a passkey proves the device AND the person, so it is a complete two-factor
sign-in (see ``apps.infra.auth_app.mfa_policy`` for the staff rule).
"""
