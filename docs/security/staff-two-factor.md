# Two-factor authentication and passkeys

Two-factor authentication comes from `allauth.mfa`: the TOTP app, recovery
codes and passkeys (fingerprint, face or screen lock). It is optional for
ordinary accounts. The TOTP app is required for every account with `is_staff`
or `is_superuser`.

## Passkeys

- **Every account** can add passkeys in the settings (*Passkeys and two-factor
  sign-in*), after a recent sign-in. An account that has a second factor must
  have used it in that session.
- **Sign-in page.** "Sign in with a passkey" needs no user name and no
  password. It appears only on the address the passkeys belong to and only in
  a browser that has passkeys.
- **A passkey is a complete two-factor sign-in.** The device must verify the
  person in every ceremony (`MFA_WEBAUTHN_USER_VERIFICATION = "required"`); an
  answer without it is refused. A passkey is also accepted as the second step
  after a password and to confirm a recent sign-in.
- **Staff keep the TOTP app.** A passkey never replaces the enrolment, so a
  lost phone does not lock anybody out.
- **The address.** Passkeys belong to the host of `SCITEX_HUB_SITE_URL`, and
  only that exact origin is accepted: no subdomain, no other port, no frame of
  another site. Request headers have no part in it. Every deployment
  (production, staging, dev) therefore needs its own public https address in
  `SCITEX_HUB_SITE_URL`; a passkey made on one does not work on another.
  Without an https address (or `http://localhost`) passkeys are not offered.
  Changing the address makes the existing passkeys unusable.
- Code: `apps/infra/auth_app/passkeys/`, `static/auth_app/ts/passkeys.ts`.

## What a staff member sees

1. **No device yet.** After signing in, every page except the 2FA pages,
   sign-out, static assets and `/healthz/` redirects to the TOTP enrolment page
   (`/auth/social/2fa/totp/activate/`). API paths return
   `403 {"error": "mfa_required"}`. Enrolment first asks for the password again
   (allauth's re-authentication rule), then shows a QR code and asks for one
   code from the app. Recovery codes are generated at the same time. The
   enrolment counts as this session's second factor.
2. **Device enrolled.** The hub's sign-in page (`/auth/login/`) checks the
   password, then asks for a TOTP code, an unused recovery code or a passkey
   (`/auth/social/2fa/authenticate/`). The session is not logged in until the
   code is accepted. Social sign-in (Google / ORCID) goes through the same
   allauth stage.
3. **Session without a second step.** A staff session that was logged in some
   other way goes to `/auth/social/2fa/reauthenticate/`.
   The admin refuses it with 403.

"Trust this browser" is off (`MFA_TRUST_ENABLED = False`), so the code is
asked for in every new session.

## Where it is enforced

| Layer | Code | Rule |
|---|---|---|
| Sign-in | `apps/infra/auth_app/views/authentication.py::login_view` → `mfa_policy.begin_login` | Staff, and any account with a second factor, go through allauth's login flow and its `AuthenticateStage`. Other accounts keep the direct `login()` path unchanged. |
| Every request | `apps.infra.auth_app.mfa_policy.StaffMFAMiddleware` (first gate after authentication) | A staff **session** without a device goes to enrolment. A staff session with no MFA record goes to re-authentication and reaches nothing else, the 2FA settings included. |
| Admin | `config.security_headers.AdminAccessMiddleware` | Non-staff get 404, as before. Staff whose session has no MFA record, or who have no TOTP app, get 403. This check does not depend on the middleware above, so it still applies to bearer-token identities, which have no session. |

"Completed MFA in this session" is allauth's own per-session authentication
record (`allauth.account.authentication.get_authentication_records`, entries
with `method == "mfa"`). Only allauth's TOTP, recovery-code and passkey verifiers
write that record, plus the enrolment receiver in `mfa_policy`. The record is
cleared whenever the session is flushed.

## Settings

`config/settings/settings_auth.py`: `MFA_SUPPORTED_TYPES`, `MFA_TOTP_ISSUER`
(from `SCITEX_HUB_SITE_NAME`, default `SciTeX`), `MFA_ALLOW_UNVERIFIED_EMAIL`
and `MFA_TRUST_ENABLED`. No new environment variables are required.
`MFA_ALLOW_UNVERIFIED_EMAIL` is `True` because the hub verifies addresses in
its own signup flow. Without it, a stale allauth `EmailAddress` row would stop
a staff member from enrolling, and so from using the site.

## Operations

- **Deploy.** Install the `django-allauth[mfa]` extra (`qrcode`, `fido2`) and
  run `migrate`. This adds allauth's `mfa_authenticator` table. Existing staff
  are sent to enrolment the next time they load a page.
- **Lost device.** The staff member signs in with a recovery code and removes
  the phone's passkey in the settings. If they
  have no recovery codes either, another superuser deletes the account's
  `Authenticator` rows in the admin (*MFA → Authenticators*). The account is
  then sent to enrolment again at its next sign-in. When there is no other
  superuser, an operator with shell access on the server runs
  `python manage.py reset_two_factor <username> --yes`, which removes the TOTP
  app, the recovery codes and all passkeys.
- **API tokens.** A username and password alone never mint a token for a
  staff account: `/api/token/` and `/api/me/token/` answer it with the
  ordinary authentication failure. Staff create API keys on the settings
  page, which they reach only after MFA. Keys and JWTs are not asked for a
  second factor when used, and they never open the admin, because the admin
  requires a session MFA record. Keys a staff account created before this
  change keep working until they are revoked.
- **Enrol promptly.** Until a staff account enrols, its password alone leads
  to the enrolment page. Enrol every staff account right after the deploy.
