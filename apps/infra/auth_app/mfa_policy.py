#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Two-factor authentication policy: TOTP is REQUIRED for staff.

THE RULE. An account with ``is_staff`` or ``is_superuser`` may use a browser
session only after

1. it has enrolled a TOTP authenticator (allauth.mfa), and
2. THIS session completed an MFA step -- a TOTP code, a recovery code or a
   passkey, at sign-in, at re-authentication, or while enrolling TOTP.

A PASSKEY COMPLETES STEP 2, NEVER STEP 1. Every passkey ceremony requires the
device to verify the person (``MFA_WEBAUTHN_USER_VERIFICATION``), so it proves
possession and the person at once. But it lives on one device or one vendor
account: a staff account keeps the TOTP app (and the recovery codes made with
it) as its second way in, whatever passkeys it has. Both conditions are
checked on every request, so removing the TOTP app sends the session back to
enrolment at once.

Ordinary accounts are unaffected: MFA is optional for them, and when they
enable it allauth's own login stage asks for the code.

WHAT RECORDS "THIS SESSION COMPLETED MFA". allauth's own per-session log of
authentication steps (``allauth.account.authentication.
get_authentication_records``): every successful TOTP, recovery-code or passkey
check goes through ``allauth.mfa.base.internal.flows.post_authentication``, which appends a
``{"method": "mfa", ...}`` record bound to the user id. No hand-rolled flag: the
record is written only by allauth's verifier, and it is dropped whenever the
session is flushed (sign-out, a different user signing in).

WHERE IT IS ENFORCED.

* :func:`begin_login` -- the hub's own sign-in view hands staff and every
  MFA-enabled account to allauth's login flow, so allauth's
  ``AuthenticateStage`` asks for the code before the session is logged in.
* :class:`StaffMFAMiddleware` -- a staff browser session without a TOTP device
  is sent to enrolment; one with a device but no MFA record (a session from
  any other login path) is sent to allauth's MFA re-authentication. Until then
  it reaches only the pages that complete the step.
* ``config.security_headers.AdminAccessMiddleware`` -- the admin refuses a staff
  request whose session is not ready by the same rule, independently of the
  middleware above (defence in depth: it also covers non-session authentication such as a
  bearer JWT, which this middleware deliberately does not redirect).
"""

from __future__ import annotations

from allauth.account.authentication import get_authentication_records
from allauth.mfa.models import Authenticator
from allauth.mfa.signals import authenticator_added
from django.contrib.auth import SESSION_KEY
from django.dispatch import receiver
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import NoReverseMatch, reverse

#: allauth's method name for a completed TOTP / recovery-code / passkey step.
MFA_METHOD = "mfa"

#: Paths answered with JSON instead of a redirect (same set as the signup
#: funnel's gate, which shares the concern: an API caller must fail loudly
#: rather than follow a redirect to an HTML page).
API_PREFIXES = ("/api/", "/platform/api/")

#: URL names a staff session may always reach: the pages that complete the MFA
#: step, allauth's re-authentication (TOTP activation requires a recent one)
#: and sign-out. Managing passkeys, codes and the TOTP app comes after it.
_EXEMPT_URL_NAMES = (
    "mfa_activate_totp",
    "mfa_reauthenticate",
    "mfa_reauthenticate_webauthn",
    "account_reauthenticate",
    "account_logout",
    "auth_app:logout",
    "auth_app:signout",
    "healthz",
)

#: Fixed prefixes that never carry account state: assets and browser plumbing.
_EXEMPT_STATIC_PREFIXES = (
    "/favicon.ico",
    "/robots.txt",
    "/manifest.json",
    "/sw.js",
    "/i18n/",
)


def mfa_required(user) -> bool:
    """Is ``user`` an account for which MFA is mandatory (staff / superuser)?"""
    return bool(
        user is not None
        and user.is_authenticated
        and user.is_active
        and (user.is_staff or user.is_superuser)
    )


def password_token_allowed(user) -> bool:
    """May a username + password alone mint an API token for ``user``?

    Not for staff: a token minted that way would carry staff identity
    without a second factor. Staff create API keys from the settings page,
    which they reach only after MFA. Used as SimpleJWT's
    ``USER_AUTHENTICATION_RULE`` and by ``/api/me/token/``.
    """
    return bool(
        user is not None
        and user.is_active
        and not (user.is_staff or user.is_superuser)
    )


def has_totp(user) -> bool:
    """Has ``user`` enrolled a TOTP authenticator?"""
    return Authenticator.objects.filter(
        user_id=user.pk, type=Authenticator.Type.TOTP
    ).exists()


def has_mfa(user) -> bool:
    """Has ``user`` enabled any second factor allauth would ask for at login?"""
    return Authenticator.objects.filter(
        user_id=user.pk,
        type__in=[Authenticator.Type.TOTP, Authenticator.Type.WEBAUTHN],
    ).exists()


def session_completed_mfa(request, user) -> bool:
    """Did THIS session complete an MFA step for ``user``? (allauth's record)"""
    if not hasattr(request, "session"):
        return False
    return any(
        record.get("method") == MFA_METHOD
        for record in get_authentication_records(request, user)
    )


def staff_session_ready(request, user) -> bool:
    """The staff rule: MFA completed in THIS session, and TOTP enrolled."""
    return session_completed_mfa(request, user) and has_totp(user)


def is_session_authenticated(request, user) -> bool:
    """Is ``request.user`` the user logged into this request's SESSION?

    False for identities resolved without a session login (bearer JWT, API
    key, on-site agent tokens): those carry no browser session to send through
    an enrolment page.
    """
    session = getattr(request, "session", None)
    if session is None or user.pk is None:
        return False
    return session.get(SESSION_KEY) == user._meta.pk.value_to_string(user)


def note_password_given(request, user) -> None:
    """Note in the session that ``user`` has just given the password.

    allauth asks for the password before a sensitive change unless it was given
    a moment ago (``ACCOUNT_REAUTHENTICATION_TIMEOUT``). Its own sign-in keeps
    this note; the Hub's did not, so the authenticator page asked for the
    password again right after it. An account with a second factor gets no note:
    its password alone is not enough for such a change.
    """
    if has_mfa(user):
        return
    from allauth.account.internal.flows.login import record_authentication

    record_authentication(request, user, method="password", reauthenticated=True)


def begin_login(request, user, *, redirect_url: str):
    """Sign ``user`` in through allauth's login flow (stages included).

    Used by the hub's sign-in view for staff and for every account with a
    second factor. allauth runs its login stages. ``AuthenticateStage``
    redirects to the code / passkey prompt when the user has one, and the session is
    logged in only after the stage completes. A staff member without a device
    is logged in and then sent to enrolment by :class:`StaffMFAMiddleware`.
    """
    from allauth.account.app_settings import EmailVerificationMethod
    from allauth.account.utils import perform_login

    from .email_addresses import prompt_verification

    # The hub's sign-in does not refuse an account whose address predates
    # mandatory verification; it asks it to confirm (as the direct path
    # does). Without OPTIONAL here, allauth's mandatory setting would stop
    # such a staff account at a "verify your e-mail" page: a lockout.
    prompt_verification(request, user)
    note_password_given(request, user)
    return perform_login(
        request,
        user,
        email_verification=EmailVerificationMethod.OPTIONAL,
        redirect_url=redirect_url,
    )


def is_navigation(request) -> bool:
    """Is this a top-level page load (or a form post from a page)?

    Browsers mark background requests with ``Sec-Fetch-Mode`` (``cors``,
    ``same-origin``, ``no-cors``) and many scripts with
    ``X-Requested-With``; a request without either is treated as a
    navigation, as non-browser clients and older browsers expect.
    """
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return False
    mode = request.headers.get("Sec-Fetch-Mode")
    return mode is None or mode == "navigate"


def _exempt_prefixes() -> tuple[str, ...]:
    from django.conf import settings

    prefixes = list(_EXEMPT_STATIC_PREFIXES)
    for setting in ("STATIC_URL", "MEDIA_URL"):
        value = getattr(settings, setting, "") or ""
        if value.startswith("/") and value != "/":
            prefixes.append(value)
    for name in _EXEMPT_URL_NAMES:
        try:
            prefixes.append(reverse(name))
        except NoReverseMatch:
            continue
    return tuple(prefixes)


class StaffMFAMiddleware:
    """Hold a staff browser session on MFA until it is enrolled and verified.

    Placed directly after the authentication middlewares and BEFORE every
    other gate (the signup funnel's included), so a staff session cannot reach
    any product, status, dev or plugin surface -- nor the admin -- without
    MFA. Exempt: the MFA pages, sign-out, assets and the health check.
    """

    sync_capable = True
    async_capable = False

    def __init__(self, get_response):
        self.get_response = get_response
        self._exempt = None

    def __call__(self, request):
        user = getattr(request, "user", None)
        if not mfa_required(user) or not is_session_authenticated(request, user):
            return self.get_response(request)
        if staff_session_ready(request, user):
            return self.get_response(request)
        if self._exempt is None:
            self._exempt = _exempt_prefixes()
        if request.path.startswith(self._exempt):
            return self.get_response(request)

        enrolled = has_totp(user)
        target = reverse("mfa_reauthenticate" if enrolled else "mfa_activate_totp")
        if request.path.startswith(API_PREFIXES):
            return JsonResponse(
                {
                    "error": "mfa_required",
                    "detail": (
                        "Staff accounts must complete two-factor sign-in in this session."
                        if enrolled
                        else "Staff accounts must enrol a TOTP authenticator."
                    ),
                    "mfa_url": target,
                },
                status=403,
            )
        if not is_navigation(request):
            # Background requests (fetch/XHR, EventSource, prefetch) are
            # refused, never redirected: following a redirect to the
            # enrolment page would draw a NEW TOTP secret into the session
            # behind the page the person is reading, and the code from the
            # QR code shown to them would then be refused.
            from django.http import HttpResponseForbidden

            return HttpResponseForbidden(
                "Two-factor authentication is required for this account."
            )
        if enrolled:
            # allauth's re-authentication view returns to ``next`` afterwards.
            from urllib.parse import urlencode

            target = f"{target}?{urlencode({'next': request.get_full_path()})}"
        return redirect(target)


@receiver(authenticator_added, dispatch_uid="auth_app.mfa_policy.enrolment_is_mfa")
def record_enrolment_as_mfa(sender, request, user, authenticator, **kwargs):
    """Count TOTP enrolment as this session's MFA step (adding a passkey is not).

    Activation already proves possession of the new secret (allauth validates a
    code generated from it) on top of a recent password re-authentication --
    the same two factors as a sign-in. Without this record a staff member who
    just enrolled would be asked for a second code on the very next page.
    """
    if authenticator.type != Authenticator.Type.TOTP or request is None:
        return
    from allauth.account.internal.flows.login import record_authentication

    record_authentication(
        request,
        user,
        MFA_METHOD,
        id=authenticator.pk,
        type=authenticator.type,
        enrolled=True,
    )
    # allauth sends this signal from transaction.on_commit, so it may run after
    # SessionMiddleware has already saved the session (e.g. a request-wide
    # transaction); save explicitly so the record is never lost.
    request.session.save()


# EOF
