#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Authentication views: signup, login, logout."""

from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.shortcuts import redirect, render
from django.utils.text import format_lazy
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext

from ..forms import LoginForm, SignupForm
from ..mfa_policy import begin_login, has_mfa, mfa_required
from ..models import CODE_VALIDITY, PendingSignup, UserProfile

#: How long a code is valid, RENDERED FROM THE MODEL'S OWN CONSTANT rather than
#: retyped. The previous wording promised 60 minutes while the model enforced
#: 10 — a false claim in a message whose entire job is to be truthful about
#: what just happened. Deriving it means the two can never disagree again.
_CODE_VALIDITY_MINUTES = int(CODE_VALIDITY.total_seconds() // 60)

#: Cookie of the retired multi-account switcher. Nothing reads it any more;
#: sign-in and sign-out expire it so old browsers drop it.
LEGACY_DEVICE_COOKIE = "device_id"

#: THE ONE response for a signup attempt, used by EVERY outcome: a fresh
#: account, a resumed pending signup, a resend, an already-ACTIVE account and
#: the collision cases. Deliberately conditional — "if that address can be
#: used" — because it has to be TRUE in all of them, and because identical
#: wording is what stops the endpoint being an account-enumeration oracle. The
#: actionable routes (verify / sign in / reset) are offered to everyone, so
#: offering them signals nothing about whether this address exists.
_SIGNUP_RESPONSE_MESSAGE = format_lazy(
    gettext_lazy(
        "If that address can be used for a SciTeX account, we've sent a "
        "verification code to it — check your inbox and spam folder. The code is "
        "valid for {minutes} minutes. If you already have an "
        "account, sign in instead, or reset your password if you've forgotten it."
    ),
    minutes=_CODE_VALIDITY_MINUTES,
)


def _verify_page(email: str) -> str:
    """The verification page for ``email``, with the address URL-ENCODED.

    scitex-hub#1234, found on dev: the redirect used to interpolate the raw
    address, so ``+`` arrived as a space ("a+b@x" became "a b@x"). The page
    then submitted the mangled address, no pending signup matched it, and
    every plus-addressed sign-up (common with Gmail) could never verify.
    """
    from urllib.parse import urlencode

    from django.urls import reverse

    return f"{reverse('auth_app:verify_email')}?{urlencode({'email': email})}"


def _send_pending_signup_code(request, user, email, logger) -> bool:
    """Issue a fresh verification code for a PENDING signup and mail it.

    Shared by the resume path so a resent code is created exactly the way the
    original one was — one code path, not two that can drift.
    """
    from apps.infra.project_app.services.email_service import EmailService

    from ..sign_up_code import code_to_send, code_was_sent, minutes_left

    # DEFENCE IN DEPTH (PR #775 security hold). The classifier no longer hands
    # out a row the submitter has not proven, but the invariant belongs HERE as
    # well as there: a verification code is only ever minted for the identity
    # that will RECEIVE it. Binding user=<one row> with email=<someone else> IS
    # the takeover, so this refuses rather than trusting its caller — a future
    # call site must not be able to reintroduce the bug by accident.
    if (getattr(user, "email", "") or "").strip().lower() != (
        email or ""
    ).strip().lower():
        logger.error(
            "REFUSING to mint a verification code: the pending row's own email "
            "does not match the address the code would be sent to."
        )
        return False

    # DELIVERY-FIRST, ROLLBACK-SAFE (PR #775 sixth review, P0). The mint used to
    # be LEFT IN PLACE when the send failed or raised, and the verify endpoint
    # picks the NEWEST unverified row — so a failed resume stranded the previous
    # usable code behind a code nobody had received. The failure mode of the
    # recovery path was to destroy recovery. This is the same defect that was
    # fixed in resend_otp_api; this is its second call site, and the reason it
    # was worth fixing twice is that fixing one call site is not fixing a class.
    verification, minted = code_to_send(user, email)
    try:
        success, message = EmailService.send_otp_email(
            email=email,
            otp_code=verification.code,
            verification_type="signup",
            minutes=minutes_left(verification),
        )
    except Exception as exc:
        success, message = False, str(exc)
    if not success:
        logger.error(f"Failed to re-send verification email: {message}")
        if minted:
            verification.delete()
        return False
    code_was_sent(verification)
    return True


def signup(request):
    """User signup view with email verification required."""
    import logging

    from apps.infra.project_app.services.email_service import EmailService

    logger = logging.getLogger(__name__)

    # Signup page should always be accessible - no authentication required
    # Users come here specifically to create an account

    if request.method == "POST":
        form = SignupForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data["email"]
            username = form.cleaned_data["username"]
            password = form.cleaned_data["password"]

            # LIFECYCLE DECISION (hub auth lifecycle P0). This block replaces a
            # dead end: the form used to reject any existing row before we got
            # here, so the inactive-account branch was unreachable and its
            # "wait 1 hour for the account to expire" advice pointed at an
            # expiry nothing ever performed.
            from django.db import IntegrityError

            from ..models import EmailVerification
            from ..pending_signup import (
                SignupCollision,
                claim_send,
                classify_and_reclaim,
                consume_resend_budget,
            )
            from apps.infra.gitea_app.services.own_account import name_is_taken

            from ..signup_address import change_address, remember_signup, started_here

            # ONE PRESS, ONE MAIL. The form was pressed again while the first
            # press still talked to the mail server, and the second request
            # found the account of the first and mailed a second code. Asked
            # for every address, whatever is found behind it.
            may_send = claim_send(email) and consume_resend_budget(email)

            # Back from the code page with another address: the same sign-up,
            # made in this browser, goes to the corrected one.
            mine = started_here(request)
            if (
                mine is not None
                and mine.username.lower() == username.lower()
                and mine.email.lower() != email.lower()
            ):
                moved = change_address(request, email)
                if moved is not None:
                    moved.set_password(password)
                    moved.save(update_fields=["password"])

            # ATOMIC, LOCKED, REVALIDATED (PR #775 third review). This used to
            # classify and then delete/re-create with NOTHING held in between, so
            # a concurrent verification could activate the row in that window and
            # the expired branch would delete a live account. classify_and_reclaim
            # re-reads the row under select_for_update and checks every
            # precondition again before it removes anything.
            collision, existing_user = classify_and_reclaim(email, username)

            if collision is SignupCollision.PENDING_EXPIRED and existing_user:
                # RE-ARM IN PLACE — NO DESTRUCTIVE REPLACEMENT (PR #775 fifth
                # review, P0). This branch deleted the stale row and let the flow
                # re-create it. The two halves were SEPARATE transactions: the
                # freed username was up for grabs by any concurrent request, and
                # a create/profile failure destroyed the old row — plus the Gitea
                # side effects already performed for it — with nothing to roll
                # back to.
                #
                # The request path now RE-ARMS the same row instead of replacing
                # it. Purging an abandoned address stays the cleanup command's
                # job, where it is deliberate and racing nothing.
                # BUDGET EXHAUSTED MUST BE INDISTINGUISHABLE (PR #775 review, P0).
                # This branch used to render HTTP 200 with a rate-limit warning
                # while every other outcome returned 302 with the generic message,
                # so an anonymous caller could tell "this address already has a
                # pending signup" from any collision by STATUS CODE alone — even
                # after the text was unified. The decision to skip the send is
                # therefore internal: no code is sent, and the caller receives the
                # same conditional response as every other outcome. The message is
                # deliberately conditional ("if that address can be used …"), so it
                # stays truthful without confirming anything.
                if may_send:
                    _send_pending_signup_code(request, existing_user, email, logger)
                messages.success(request, _SIGNUP_RESPONSE_MESSAGE)
                return redirect(_verify_page(email))

            elif collision is SignupCollision.PENDING_LIVE:
                # I2/I5: inside the window the account stands; the only useful
                # action is another code, and that is rate limited per address.
                # ATOMIC spend (PR #775 fourth review): check-then-record let
                # two parallel requests both pass the check and both send.
                # BUDGET EXHAUSTED MUST BE INDISTINGUISHABLE (PR #775 review, P0).
                # This branch used to render HTTP 200 with a rate-limit warning
                # while every other outcome returned 302 with the generic message,
                # so an anonymous caller could tell "this address already has a
                # pending signup" from any collision by STATUS CODE alone — even
                # after the text was unified. The decision to skip the send is
                # therefore internal: no code is sent, and the caller receives the
                # same conditional response as every other outcome. The message is
                # deliberately conditional ("if that address can be used …"), so it
                # stays truthful without confirming anything.
                if may_send:
                    _send_pending_signup_code(request, existing_user, email, logger)
                messages.success(request, _SIGNUP_RESPONSE_MESSAGE)
                return redirect(_verify_page(email))

            elif collision in (
                SignupCollision.ACTIVE,
                SignupCollision.SPLIT,
                SignupCollision.ONE_SIDED,
                SignupCollision.INACTIVE_NOT_PENDING,
            ):
                # I1/I4: an ACTIVE account is never recreated and never deleted
                # here; SPLIT means two different accounts hold the submitted
                # email and username; ONE_SIDED means only one of them matched
                # anything at all (PR #775 security hold — this used to be
                # treated as the matched row's own signup, which let a POST of
                # attacker_email + victim_username mint an OTP bound to the
                # victim and mail it to the attacker).
                #
                # All three answer with the SAME message a real signup gets and
                # touch NOTHING: no send, no delete, no password, no email
                # change, no login. That is what stops the response being an
                # enumeration oracle AND what stops it being a takeover.
                logger.info("Signup attempt matched an existing account; generic reply")
                messages.success(request, _SIGNUP_RESPONSE_MESSAGE)
                return redirect(_verify_page(email))

            # A name of the Git server is somebody's as well. Answered like any other
            # taken name; the form's own check says so while it is typed.
            if name_is_taken(username):
                logger.info("Signup attempt under a name of the Git server")
                messages.success(request, _SIGNUP_RESPONSE_MESSAGE)
                return redirect(_verify_page(email))

            # Create inactive user (cannot log in until email verified)
            #
            # The insert can still LOSE A RACE (PR #775 third review): two
            # concurrent signups can both classify NONE and both reach here. The
            # database is the only arbiter that cannot race, so its verdict is
            # taken as a collision and answered with the SAME generic response
            # used everywhere else — never with a message that would confirm
            # which value was taken.
            try:
                user = User.objects.create_user(
                    username=username,
                    email=email,
                    password=password,
                    is_active=False,  # User inactive until email verified
                )
            except IntegrityError:
                logger.info("Signup insert lost a race; generic reply")
                messages.success(request, _SIGNUP_RESPONSE_MESSAGE)
                return redirect(_verify_page(email))

            # Create user profile (should be auto-created by signal, but ensure it exists)
            UserProfile.objects.get_or_create(user=user)

            # Signing up from a guest invite makes a GUEST account: the
            # least-authority kind (one invited project, nothing provisioned).
            # Set BEFORE activation, so verification provisions nothing for
            # it. The flag can only lower the new account's authority.
            if request.session.get("guest_pending_invite"):
                from apps.infra.accounts_app.models import (
                    UserProfile as AccountProfile,
                )

                AccountProfile.objects.update_or_create(
                    user=user,
                    defaults={"account_type": AccountProfile.ACCOUNT_GUEST},
                )

            # THE TYPED MARKER (PR #775 fifth review). This is the ONE place a
            # PendingSignup may be created, and it is what makes this account a
            # SIGNUP AWAITING VERIFICATION rather than merely an inactive row.
            # The verify, resend and cleanup paths all require it. Resend and
            # email-change deliberately never create one — that separation is
            # what stops a suspended account acquiring signup authority.
            # The fleet store requires plan NOT NULL: an allowlisted ?plan=
            # wins, otherwise the newcomer default subscription-free.
            requested_plan = (
                request.POST.get("plan") or request.GET.get("plan") or ""
            ).strip()
            signup_plan = "subscription-free"
            if requested_plan:
                try:
                    from apps.infra.public_app.services.billing_provider import (
                        resolve_signup_plan,
                    )

                    if resolve_signup_plan(requested_plan) is not None:
                        signup_plan = requested_plan
                except Exception:
                    pass
            PendingSignup.objects.create(user=user, email=email, plan=signup_plan)
            remember_signup(request, user)

            # Only a NEW account reaches here (every collision branch returned
            # above), so the funnel counts each signup exactly once.
            from ..onboarding import begin_signup

            begin_signup(user, email, source="email")

            # No Gitea or Linux account yet: those are created when the
            # address is verified and the account becomes active
            # (accounts_app.signals.create_user_profile).

            # Create email verification record

            verification = EmailVerification.objects.create(
                user=user,
                email=email,
            )

            # Send verification email
            try:
                success, message = EmailService.send_otp_email(
                    email=email, otp_code=verification.code, verification_type="signup"
                )

                if success:
                    logger.info(f"Verification email sent to {email}")
                    # SAME message as every other outcome, deliberately — see
                    # _SIGNUP_RESPONSE_MESSAGE. A distinct "Account created!"
                    # here would be the enumeration oracle: identical wording
                    # for create/resend/resume/already-active is the point.
                    messages.success(request, _SIGNUP_RESPONSE_MESSAGE)
                    # Redirect to email verification page
                    return redirect(_verify_page(email))
                else:
                    logger.error(
                        f"Failed to send verification email to {email}: {message}"
                    )
                    # Don't delete user - let them retry verification
                    # GENERIC, like every other signup outcome (PR #775 review).
                    # A distinct "the email failed to send" told a caller that the
                    # account had JUST been created — i.e. that the address was
                    # NOT already registered. That is the same enumeration oracle
                    # the collision paths were unified to close.
                    messages.success(request, _SIGNUP_RESPONSE_MESSAGE)
                    return redirect(_verify_page(email))
            except Exception as e:
                logger.error(f"Error during signup for {email}: {str(e)}")
                # Don't delete user - keep the account
                # GENERIC for the same reason as the branch above.
                messages.success(request, _SIGNUP_RESPONSE_MESSAGE)
                return redirect(_verify_page(email))
    else:
        # Arriving from a guest invite sent by email: offer that address.
        form = SignupForm(
            initial={"email": request.session.get("guest_pending_email", "")}
        )

    context = {
        "form": form,
    }
    return render(request, "auth_app/signup.html", context)


_CONTINUE_APP_NAMES = {
    "stats": "Stats",
    "scholar": "Scholar",
    "writer": "Writer",
    "figrecipe": "FigRecipe",
    "cards": "Cards",
    "storage": "Storage",
    "agent-container": "Agent Container",
    "clew": "Clew",
    "console": "Console",
    "docs": "Docs",
}


def _is_safe_next(request, value) -> bool:
    """Same-origin ``next`` only — never an external or protocol-relative URL."""
    if not value:
        return False
    from django.utils.http import url_has_allowed_host_and_scheme

    return url_has_allowed_host_and_scheme(
        value,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    )


def _continue_app_name(next_value):
    """Display name of the app a ``/apps/<name>/…`` return points at, else None."""
    if not next_value or not next_value.startswith("/"):
        return None
    parts = [p for p in next_value.split("?", 1)[0].split("/") if p]
    if len(parts) >= 2 and parts[0] == "apps":
        return _CONTINUE_APP_NAMES.get(parts[1])
    return None


def _resume_pending_signup_on_signin(request, username, password):
    """Send an unverified account back to verification instead of a dead end.

    scitex-hub#1234. ``authenticate()`` returns None for an inactive user. So
    someone who signed up, never received or entered their code, and came back
    later to sign in was told "Invalid username or password". Their password
    was right, and nothing on the page said what to do next.

    This path runs ONLY after the submitter has proven the password of a
    PENDING signup (inactive AND carrying the typed PendingSignup marker), so it
    reveals nothing to anyone who does not already hold the credentials. An
    administrator-disabled account has no marker and still gets the generic
    error. A fresh code is sent within the same per-address budget as every
    other resend.

    Returns a redirect to the verification page, or None to fall through to the
    generic error.
    """
    import logging

    from ..pending_signup import (
        claim_send,
        consume_resend_budget,
        has_pending_evidence,
    )

    logger = logging.getLogger(__name__)
    user = User.objects.filter(username=username, is_active=False).first()
    if user is None or not user.check_password(password):
        return None
    if not has_pending_evidence(user, user.email):
        return None
    if claim_send(user.email) and consume_resend_budget(user.email):
        _send_pending_signup_code(request, user, user.email, logger)
    messages.info(
        request,
        _(
            "Your email address is not verified yet. If that address can receive mail, a new verification code is on its way. It is valid for %(minutes)s minutes. Check your inbox and spam folder."
        )
        % {"minutes": _CODE_VALIDITY_MINUTES},
    )
    return redirect(_verify_page(user.email))


def login_view(request):
    """User login view with authentication."""
    from ..onboarding import resolve_post_login_url

    # The login gate carries its return in ?next= (e.g. /apps/stats/). The
    # signin form re-posts it as a hidden field, so read POST first (B2).
    raw_next = request.POST.get("next") or request.GET.get("next")
    safe_next = raw_next if _is_safe_next(request, raw_next) else None

    if request.method == "POST":
        form = LoginForm(request.POST)
        if form.is_valid():
            username = form.cleaned_data["username"]
            password = form.cleaned_data["password"]

            # Check if username is actually an email
            if "@" in username:
                try:
                    user_obj = User.objects.get(email=username)
                    username = user_obj.username
                except User.DoesNotExist:
                    pass

            # Authenticate user
            user = authenticate(request, username=username, password=password)

            if user is not None and (mfa_required(user) or has_mfa(user)):
                # Staff (MFA mandatory) and any account with a second factor
                # sign in through allauth's login flow, whose MFA stage asks
                # for the TOTP / recovery code BEFORE the session is logged
                # in. Ordinary accounts keep the direct path below unchanged.
                # The expiry set now survives login()'s session-key cycle.
                if form.cleaned_data.get("remember_me"):
                    request.session.set_expiry(settings.REMEMBER_ME_SESSION_AGE)
                else:
                    request.session.set_expiry(0)
                response = begin_login(
                    request,
                    user,
                    redirect_url=resolve_post_login_url(user, raw_next, request),
                )
                response.delete_cookie(LEGACY_DEVICE_COOKIE, samesite="Lax")
                return response

            if user is not None:
                login(request, user)
                # Accounts from before verification was mandatory are not
                # refused; they are asked to confirm their address.
                from ..email_addresses import prompt_verification

                prompt_verification(request, user)

                # Remember me: REMEMBER_ME_SESSION_AGE; otherwise browser close.
                if form.cleaned_data.get("remember_me"):
                    request.session.set_expiry(settings.REMEMBER_ME_SESSION_AGE)
                else:
                    request.session.set_expiry(0)

                # Funnel is the authority (payment gate wins); otherwise honor
                # the login gate's safe same-origin return (B2).
                next_page = resolve_post_login_url(user, raw_next, request)

                messages.success(
                    request,
                    _("Welcome back, @%(username)s!") % {"username": user.username},
                )

                response = redirect(next_page)
                response.delete_cookie(LEGACY_DEVICE_COOKIE, samesite="Lax")
                return response

            from ..login_throttle import client_ip, retry_after

            wait = retry_after(username, client_ip(request))
            if not wait:
                # Checks the password of a pending signup itself, so it runs
                # only while the sign-in throttle would let the attempt
                # through.
                pending_redirect = _resume_pending_signup_on_signin(
                    request, username, password
                )
                if pending_redirect is not None:
                    return pending_redirect
            if wait:
                # Same text whether or not the account exists.
                minutes = max(1, (wait + 59) // 60)
                messages.error(
                    request,
                    ngettext(
                        "Too many failed sign-in attempts. Try again in %(minutes)d minute.",
                        "Too many failed sign-in attempts. Try again in %(minutes)d minutes.",
                        minutes,
                    )
                    % {"minutes": minutes},
                )
            else:
                messages.error(request, _("Invalid username or password."))
    else:
        form = LoginForm()

    context = {
        "form": form,
        # B2: name the gated destination and carry it through the POST.
        "next_url": safe_next,
        "continue_app": _continue_app_name(safe_next) if safe_next else None,
    }
    return render(request, "auth_app/signin.html", context)


def logout_view(request):
    """User logout view - clears all session data and redirects immediately."""
    # Clear all session data before logout
    request.session.flush()

    # Logout user
    logout(request)

    # Redirect immediately without message (cleaner UX)
    response = redirect("/")
    # Browsers may still hold the retired multi-account ``device_id`` cookie
    # (one-year lifetime). It no longer grants anything; expire it anyway so
    # a shared machine keeps no trace of who signed in on it.
    response.delete_cookie(LEGACY_DEVICE_COOKIE, samesite="Lax")
    return response


# EOF
