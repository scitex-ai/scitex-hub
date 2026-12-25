"""E-mail verification endpoints: confirm a one-time code, resend one."""

import json
import logging

from django.contrib.auth import login
from django.contrib.auth.models import User
from django.http import JsonResponse
from django.utils.translation import gettext, gettext_lazy
from django.views.decorators.http import require_http_methods

from apps.infra.project_app.services.email_service import EmailService
from apps.infra.project_app.services.failed_answer import (
    UNREADABLE_REQUEST,
    did_not_work,
)
from apps.infra.public_app.services.billing_provider import post_signup_redirect_url
from apps.security import safe_log_field

from .email_addresses import record_verified
from .models import EmailVerification
from .sign_up_code import code_to_send, code_was_sent, minutes_left

logger = logging.getLogger(__name__)


@require_http_methods(["POST"])
def verify_email_api(request):
    """API endpoint to verify email with OTP code"""
    try:
        data = json.loads(request.body)
        email = data.get("email", "").strip()
        otp_code = data.get("otp_code", "").strip()

        if not email or not otp_code:
            return JsonResponse(
                {
                    "success": False,
                    "error": gettext("Enter your e-mail address and the code."),
                },
                status=400,
            )

        # RESOLVE BY THE TYPED MARKER FIRST (PR #775 seventh review, item 5).
        # Scoping only by email let a LEGACY or CROSS-USER row with the same
        # address SHADOW the real one — and be the row consumed, marking a
        # stranger's verification used. The marker names the user the address
        # belongs to, so the code sought is THEIR code. With no marker this is an
        # email CHANGE (an active user), so it is scoped to the session's user
        # rather than to whatever row shares the address.
        try:
            from apps.infra.auth_app.models import PendingSignup

            marker = PendingSignup.objects.filter(email__iexact=email).first()
            lookup = EmailVerification.objects.filter(is_verified=False)
            if marker is not None:
                # THE marker's user AND that user's EXACT row for this
                # normalized address (item 3): a mismatched or legacy row of the
                # same user must not stand in for the one being proved.
                lookup = lookup.filter(user=marker.user, email__iexact=email.strip())
            else:
                change = request.session.get("pending_email_change") or {}
                if change.get("new_email") == email and change.get("user_id"):
                    # EXACT user AND the TARGET address (PR #775 review). An
                    # email change must consume only THAT user's row for the
                    # address they are moving TO — never a row that merely
                    # shares the address, and never another user's.
                    lookup = lookup.filter(
                        user_id=change["user_id"], email__iexact=email.strip()
                    )
                else:
                    lookup = lookup.filter(email__iexact=email)
            verification = lookup.order_by("-created_at").first()

            if not verification:
                return JsonResponse(_VERIFY_FAILURE, status=400)

            # Check if verification has expired
            if verification.is_expired():
                return JsonResponse(_VERIFY_FAILURE, status=400)

            # Verify the code
            #
            # Constant-time compare, and THROTTLED (PR #775 re-review). A
            # 6-digit code is only 10**6 possibilities: with no counter,
            # guessing was free and unlimited for the entire validity window,
            # which is what made the small keyspace matter. Five wrong guesses
            # burn the code; the owner then requests a fresh one, and that
            # request is itself rate limited.
            import secrets as _secrets

            if not _secrets.compare_digest(verification.code, otp_code):
                # The BURN is still enforced — the code is spent and the claim
                # will refuse it — but the RESPONSE no longer says so. Answering
                # "too many attempts" for an address that HAS a code while
                # answering "no such code" for one that does not is an oracle
                # reachable in five requests. A legitimate user who exhausts the
                # budget is told to request a new code, which is the right next
                # action regardless.
                verification.register_failed_attempt()
                return JsonResponse(_VERIFY_FAILURE, status=400)

            # DO NOT ACTIVATE BLINDLY (PR #775 fifth review, P0).
            #
            # verify() marked the row verified and the caller then set
            # is_active=True on whatever user the verification pointed at. That
            # made a code minted for an ADMIN-DISABLED account silently undo the
            # deactivation — a suspension bypass reachable with an email address.
            #
            # The gate has to run BEFORE verify(), because verify() itself
            # creates the verified row that has_pending_evidence() treats as a
            # disqualifying history. Email CHANGES are excluded: an active user
            # re-verifying a new address legitimately HAS that history.
            from apps.infra.auth_app.pending_signup import has_pending_evidence

            pending_change = request.session.get("pending_email_change")
            is_email_change = bool(
                pending_change and pending_change.get("new_email") == email
            )
            if not is_email_change and not has_pending_evidence(
                verification.user, verification.email
            ):
                logger.warning(
                    "Refusing to activate a row with no pending signup behind it"
                )
                return JsonResponse(
                    {
                        "success": False,
                        "error": gettext(
                            "This account cannot be activated from here. Please contact support."
                        ),
                    },
                    status=400,
                )

            # ATOMIC, SINGLE-USE CLAIM (PR #775 sixth review, P0). The fetch, the
            # comparison and the marking used to run with NO lock held across
            # them, so two concurrent requests carrying the same code could both
            # pass the comparison and both activate — a reused code, and a second
            # activation its owner never performed. F() only ever protected the
            # wrong-attempt counter.
            if not verification.claim():
                logger.warning("Verification code already used or expired")
                return JsonResponse(
                    {
                        "success": False,
                        "error": gettext(
                            "This verification code has already been used or has expired. Please request a new one."
                        ),
                    },
                    status=400,
                )

            # LIFECYCLE: the signup is OVER the moment it is verified, so the
            # marker is DELETED here. It must not outlive the signup, or a later
            # administrator deactivation of this account would find a pending
            # marker and could be undone by the very path this fixes.
            # (For an email CHANGE there is no marker and this is a no-op.)
            #
            # PR #934 review, blocker 1: the marker used to be deleted and
            # NOTHING written in its place, so a verified account that still owed
            # a payment method was indistinguishable from a finished one and no
            # gate could tell them apart. ``mark_verified`` does both halves in
            # one transaction — deletes the pre-verification marker and creates
            # the durable onboarding authority at PAYMENT.
            #
            # NOT for an email change: that is an ACTIVE account re-proving a new
            # address, and enrolling it in the signup funnel would gate an
            # established account behind a payment step it already passed.
            if not is_email_change:
                from apps.infra.auth_app.onboarding import mark_verified

                mark_verified(verification.user, source="email")
            else:
                from apps.infra.auth_app.models import PendingSignup

                PendingSignup.objects.filter(user=verification.user).delete()

            # Check if this is an email change verification
            pending_change = request.session.get("pending_email_change")
            if pending_change and pending_change.get("new_email") == email:
                # Update user's email
                user = User.objects.get(id=pending_change["user_id"])
                old_email = user.email
                user.email = email
                user.save()
                record_verified(user, email)

                # Clear session
                del request.session["pending_email_change"]

                logger.info(
                    "Email changed from %s to %s for user %s",
                    safe_log_field(old_email),
                    safe_log_field(email),
                    safe_log_field(user.username),
                )
                return JsonResponse(
                    {
                        "success": True,
                        "message": gettext("Email updated successfully!"),
                        "redirect_url": "/accounts/settings/account/",
                    }
                )

            # Regular signup verification
            # Activate the user
            user = verification.user
            user.is_active = True
            user.save()
            record_verified(user, user.email)

            # Log the user in
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")

            # Send welcome email
            try:
                EmailService.send_welcome_email(user)
            except Exception as e:
                logger.warning(
                    f"Failed to send welcome email to {user.email}: {str(e)}"
                )

            logger.info("Email verified successfully for %s", safe_log_field(email))
            return JsonResponse(
                {
                    "success": True,
                    "message": gettext("Email verified successfully!"),
                    "redirect_url": post_signup_redirect_url(user),
                }
            )

        except EmailVerification.DoesNotExist:
            return JsonResponse(
                {
                    "success": False,
                    "error": gettext(
                        "That code could not be verified. Request a new one, or sign in if you already have an account."
                    ),
                },
                status=404,
            )

    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": UNREADABLE_REQUEST}, status=400)
    except Exception as e:
        logger.error(f"Error during email verification: {str(e)}")
        return JsonResponse(
            {
                "success": False,
                "error": did_not_work(),
            },
            status=500,
        )


#: ONE response for EVERY private-email verification failure: no such pending
#: verification, an expired code, a wrong code, or a burned one. Distinct bodies
#: (and distinct statuses) told a caller whether an address had a code at all —
#: the same enumeration the reset path had. The burn is still ENFORCED; only the
#: response stopped advertising it.
_VERIFY_FAILURE = {
    "success": False,
    "error": gettext_lazy(
        "That code does not work. Please use the one in the newest mail, or have a new one sent. If you already have an account, sign in."
    ),
}

#: THE ONE resend response. Every non-malformed request gets this exact body
#: and status, whether or not an account exists, whether or not mail went out.
#: Different bodies for found/not-found made the endpoint an enumeration oracle
#: (PR #775 re-review).
#: ``wait_seconds`` (until the button works again) is about the ADDRESS that was
#: typed: it is taken for every request alike (pending_signup.claim_send).
_RESEND_RESPONSE = {
    "success": True,
    "message": gettext_lazy(
        "If that address can be used for a SciTeX account, a new verification code has been sent. Check your inbox and spam folder."
    ),
}


def _resend_answer(email: str, *, too_soon=False, too_many=False):
    from apps.infra.auth_app.pending_signup import RESEND_WAIT_SECONDS, seconds_to_wait

    # A number of its own only where nothing was looked up: how long the mail
    # server took would tell that there was somebody to write to.
    answer = {**_RESEND_RESPONSE, "wait_seconds": RESEND_WAIT_SECONDS}
    if too_soon:
        answer["wait_seconds"] = seconds_to_wait(email)
        answer["message"] = gettext(
            "A code was just sent. Please look into the newest mail, also in the spam folder."
        )
    elif too_many:
        answer["success"] = False
        answer["error"] = gettext(
            "Several codes were already sent to this address. Please look for the newest mail, also in the spam folder, or write to us."
        )
    return JsonResponse(answer, status=200)


def _resend_for_address_change(user, email: str) -> None:
    """The same button for somebody who changes the address of an account."""
    verification, minted = code_to_send(user, email)
    success, message = EmailService.send_otp_email(
        email=email,
        otp_code=verification.code,
        verification_type="email_change",
        minutes=minutes_left(verification),
    )
    if success:
        code_was_sent(verification)
        return
    logger.error("Failed to resend the code of an address change: %s", message)
    if minted:
        verification.delete()


@require_http_methods(["POST"])
def resend_otp_api(request):
    """API endpoint to resend OTP verification code.

    SECURITY (PR #775 re-review). Three removals of ways this endpoint was more
    useful to an attacker than to a user:

    1. CSRF PROTECTION RESTORED. It was ``@csrf_exempt`` — a state-changing
       POST (it mints a code and sends mail) that any third-party page could
       fire on a visitor's behalf.
    2. RATE LIMITED, and the budget is spent BEFORE the lookup, so a caller
       probing addresses that do not exist pays exactly what a caller mailing a
       real user pays. Previously unlimited: a mail-bomb at machine speed, and
       a way to invalidate a victim's outstanding code at will.
    3. ONE INDISTINGUISHABLE RESPONSE. "Account found" and "not found" used to
       return different bodies. Now every non-malformed request gets the same
       body and status. The 400 for a MISSING field is kept, because that is a
       fact about the REQUEST, not about any account.

    The code is bound to the ROW's own address (``user.email``), never to the
    submitted string, so this endpoint cannot be aimed at a third party either.
    """
    from django.db import transaction

    from apps.infra.auth_app.pending_signup import (
        claim_send,
        consume_resend_budget,
        has_pending_evidence,
    )

    try:
        data = json.loads(request.body)
        email = data.get("email", "").strip()

        if not email:
            return JsonResponse(
                {"success": False, "error": gettext("Enter your e-mail address.")},
                status=400,
            )

        # One mail for one press, and the budget is spent ATOMICALLY, both
        # before any lookup: these two answers are about the typed address only.
        if not claim_send(email):
            return _resend_answer(email, too_soon=True)
        if not consume_resend_budget(email):
            return _resend_answer(email, too_many=True)

        change = request.session.get("pending_email_change") or {}
        if (
            request.user.is_authenticated
            and change.get("user_id") == request.user.pk
            and change.get("new_email") == email
        ):
            _resend_for_address_change(request.user, email)
            return _resend_answer(email)

        # RESOLVE VIA THE MARKER, NOT BY EMAIL (PR #775 seventh review, item 5).
        # Matching users by email ALONE can pick a LEGACY or cross-user row that
        # happens to share the address, and the code would then be minted for
        # the wrong person. The marker names the user this address actually
        # belongs to, so the code is minted for THAT user or for nobody.
        from apps.infra.auth_app.models import PendingSignup

        marker = PendingSignup.objects.filter(email__iexact=email).first()
        user = marker.user if marker is not None else None

        # PENDING EVIDENCE REQUIRED (PR #775 fifth review, P0).
        #
        # Matching on is_active=False ALONE was a deactivation bypass: an
        # ADMIN-DISABLED account is inactive too, and this endpoint would mail it
        # a code that the verify endpoint then used to switch it back on. An
        # address was the only thing an attacker needed. No pending signup, no
        # code — and the response stays the single generic one either way.
        if user is None or user.is_active or not has_pending_evidence(user, email):
            return _resend_answer(email)

        # DELIVERY FIRST, RETIRE SECOND (PR #775 fourth review). The old order
        # retired the outstanding code and THEN minted a replacement, so a send
        # failure left the user with NO working code: the failure mode of the
        # recovery path was to make recovery impossible. The previous code is
        # now retired only once the replacement has actually been delivered.
        with transaction.atomic():
            locked = User.objects.select_for_update().filter(pk=user.pk).first()
            if locked is None:
                return _resend_answer(email)

            # REVALIDATE UNDER THE LOCK (PR #775 eighth review, item 3). Every
            # check above ran OUTSIDE the lock, so between them and here the
            # account could have been activated, or its marker removed. Without
            # this, a code gets minted for a row that is no longer a pending
            # signup — the checks would have been a snapshot, not a guard.
            from apps.infra.auth_app.models import PendingSignup as _Pending

            still_pending = (
                not locked.is_active
                and _Pending.objects.filter(
                    user=locked, email__iexact=email.strip()
                ).exists()
            )
            if not still_pending:
                return _resend_answer(email)

            verification, minted = code_to_send(locked, locked.email)

            try:
                success, message = EmailService.send_otp_email(
                    email=locked.email,
                    otp_code=verification.code,
                    verification_type="signup",
                    minutes=minutes_left(verification),
                )
            except Exception as e:
                success, message = False, str(e)

            if not success:
                # Roll the mint back and KEEP the code that already worked.
                logger.error(f"Failed to resend verification email: {message}")
                if minted:
                    verification.delete()
                return _resend_answer(email)

            # Delivered: only now retire the codes it supersedes.
            code_was_sent(verification)

        return _resend_answer(email)

    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": UNREADABLE_REQUEST}, status=400)
    except Exception as e:
        logger.error(f"Error during OTP resend: {str(e)}")
        return JsonResponse(
            {"success": False, "error": did_not_work()},
            status=500,
        )


# EOF
