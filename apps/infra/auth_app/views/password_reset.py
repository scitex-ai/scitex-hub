#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Password reset views: forgot password, reset password confirmation."""

from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.models import User
from django.contrib.auth.tokens import default_token_generator
from django.shortcuts import redirect, render
from django.utils.encoding import force_str
from django.utils.html import format_html
from django.utils.http import urlsafe_base64_decode
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.security import safe_log_field
from config import branding

#: ONE response for EVERY password-reset outcome: address known, unknown, or a
#: send that failed. The code used two DIFFERENT success messages, so a caller
#: could read from the page whether an address was registered — and the send
#: outcome leaked as well. Both are facts about the INBOX OWNER, not about the
#: person asking.
_RESET_RESPONSE = gettext_lazy(
    "If an account with this email exists, you will receive password reset "
    "instructions."
)


def _reset_feedback(request, email: str, registered: bool, sent: bool) -> None:
    """Queue the on-screen feedback for a password-reset request.

    PRODUCTION (DEBUG=False): the single indistinguishable _RESET_RESPONSE for
    every outcome — a caller must not be able to tell whether an address is
    registered or whether a send succeeded (both are facts about the inbox
    owner, not the requester). This is the enumeration-oracle guard.

    DEBUG (this dev server): the real outcome, so an operator debugging mail
    delivery sees "sent to X" vs "no account for X" vs "send failed (…)"
    instead of the generic line. The DEBUG value is never served to real
    visitors (the live site runs DEBUG=False), so the guard holds in
    production. (operator 2026-09-13: the generic banner alone made the reset
    path look broken — no feedback at all.)
    """
    if not settings.DEBUG:
        messages.success(request, _RESET_RESPONSE)
        return
    if not registered:
        messages.warning(
            request,
            _("(debug) No account for %(email)s; no email sent.") % {"email": email},
        )
    elif sent:
        messages.success(
            request,
            _("(debug) Password reset email sent to %(email)s.") % {"email": email},
        )
    else:
        messages.error(
            request,
            _("(debug) Send FAILED for %(email)s — see server log.") % {"email": email},
        )


def _reset_mail(user, reset_url: str) -> tuple[str, str, str]:
    """(subject, text, HTML) of the reset mail, in the requester's language."""
    site_url = getattr(settings, "SITE_URL", "http://127.0.0.1:8000")
    names = {"username": user.username, "url": reset_url}
    text = (
        _(
            """Hello %(username)s,

You requested a password reset for your SciTeX account.

Click the link below to reset your password:
%(url)s

This link will expire in 24 hours.

If you didn't request this, please ignore this email.

Best regards,
The SciTeX Team
"""
        )
        % names
    )
    html = format_html(
        """
            <!DOCTYPE html>
            <html>
            <head>
            </head>
            <body>
            <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
                <div style="text-align: left; margin-bottom: 30px;">
                    <img src="{site_url}/static/{header_icon}" alt="SciTeX" width="48" height="48" style="height: 48px; width: 48px; margin-bottom: 20px;">
                    <h2 style="margin-top: 20px;">{title}</h2>
                </div>

                <div style="background: #f8f9fa; padding: 20px; border-radius: 8px; margin-bottom: 20px;">
                    <p>{hello}</p>
                    <p>{requested}</p>

                    <div style="text-align: center; margin: 30px 0;">
                        <a href="{reset_url}" style="display: inline-block; background: #4a6baf; color: white; padding: 12px 24px; text-decoration: none; border-radius: 6px; font-weight: bold;">
                            {button}
                        </a>
                    </div>

                    <p><strong>{important}</strong></p>
                    <ul>
                        <li>{expires}</li>
                        <li>{ignore}</li>
                        <li>{unchanged}</li>
                    </ul>
                </div>

                <div style="margin-top: 30px; padding-top: 20px; border-top: 1px solid #dee2e6; color: #666; font-size: 14px;">
                    <div style="text-align: center; margin-bottom: 15px;">
                        <img src="{site_url}/static/shared/images/scitex_logos/scitex-icon/scitex-icon-navy-inverted-48x48.png" alt="SciTeX" style="height: 32px; opacity: 0.6;">
                    </div>
                    <p>{concerns}</p>
                    <p>{regards}<br>{team}</p>
                </div>
            </div>
            </body>
            </html>
            """,
        site_url=site_url,
        header_icon=branding.EMAIL_HEADER_ICON,
        reset_url=reset_url,
        title=_("Password Reset Request"),
        hello=format_html(
            _("Hello <strong>{username}</strong>,"), username=user.username
        ),
        requested=_("You requested a password reset for your SciTeX account."),
        button=_("Reset Your Password"),
        important=_("Important:"),
        expires=_("This link will expire in 24 hours"),
        ignore=_("If you didn't request this reset, please ignore this email"),
        unchanged=_("Your password will not change unless you click the link above"),
        concerns=_(
            "If you didn't request this password reset, please ignore this email "
            "or contact support if you have concerns."
        ),
        regards=_("Best regards,"),
        team=_("The SciTeX Team"),
    )
    return _("Password Reset Request - SciTeX"), text, html


def forgot_password(request):
    """Forgot password page with email sending."""
    import logging

    from django.core.mail import send_mail
    from django.utils.encoding import force_bytes
    from django.utils.http import urlsafe_base64_encode

    logger = logging.getLogger(__name__)

    if request.method == "POST":
        email = request.POST.get("email", "").strip()

        if not email:
            messages.error(request, _("Please provide an email address."))
            return render(request, "auth_app/forgot_password.html")

        try:
            # CASE-INSENSITIVE, TOLERANT OF 0/1/MANY (PR #775 review, the
            # non-enumerating reset item). `User.objects.get(email=email)` was
            # three defects at once: case-SENSITIVE while the identity policy is
            # iexact; it RAISED for an unknown address; and it raised
            # MultipleObjectsReturned for duplicate legacy emails — a 500 that
            # told the caller their address was special. `.filter().first()`
            # answers the same question without raising either way.
            user = (
                User.objects.filter(email__iexact=email).order_by("date_joined").first()
            )
            if user is None:
                logger.info("Password reset requested for an unregistered address")
                _reset_feedback(request, email, registered=False, sent=False)
                return render(request, "auth_app/forgot_password.html")

            # Generate password reset token
            token = default_token_generator.make_token(user)
            uid = urlsafe_base64_encode(force_bytes(user.pk))

            # Build reset URL with correct domain
            protocol = "https" if request.is_secure() else "http"
            domain = request.get_host()
            reset_url = f"{protocol}://{domain}/auth/reset-password/{uid}/{token}/"

            subject, message, html_message = _reset_mail(user, reset_url)

            try:
                logger.info(
                    "Attempting to send password reset email to %s",
                    safe_log_field(email),
                )
                logger.info(f"From: {settings.DEFAULT_FROM_EMAIL}")
                # Reset URLs contain credentials and must stay out of logs.

                send_mail(
                    subject,
                    message,
                    settings.DEFAULT_FROM_EMAIL,
                    [email],
                    fail_silently=False,
                    html_message=html_message,
                )
                logger.info(
                    "Password reset email sent successfully to %s",
                    safe_log_field(email),
                )
                _reset_feedback(request, email, registered=True, sent=True)
            except Exception as e:
                logger.error(
                    f"Failed to send password reset email: {str(e)}", exc_info=True
                )
                # The SEND outcome is not disclosed either: whether a mailbox
                # accepted a message is a fact about its owner. The requester is
                # told one thing, always — except in DEBUG, where the real
                # failure is shown so mail problems are visible, not silent.
                _reset_feedback(request, email, registered=True, sent=False)

        except User.DoesNotExist:
            logger.info(
                "Password reset requested for non-existent email: %s",
                safe_log_field(email),
            )
            # For security, don't reveal if email exists (DEBUG shows the real
            # outcome; production stays generic).
            _reset_feedback(request, email, registered=False, sent=False)

    return render(request, "auth_app/forgot_password.html")


def reset_password(request, uidb64, token):
    """Password reset confirmation page with password update."""
    context = {
        "uidb64": uidb64,
        "token": token,
        "valid_link": False,
        "user": None,
    }

    try:
        # Decode user ID
        uid = force_str(urlsafe_base64_decode(uidb64))
        user = User.objects.get(pk=uid)

        # Validate token
        if default_token_generator.check_token(user, token):
            context["valid_link"] = True
            context["user"] = user

            # Handle POST request to update password
            if request.method == "POST":
                new_password = request.POST.get("new_password")
                confirm_password = request.POST.get("confirm_password")

                if not new_password or not confirm_password:
                    messages.error(request, _("Please provide both password fields."))
                elif new_password != confirm_password:
                    messages.error(request, _("Passwords do not match."))
                elif len(new_password) < 8:
                    messages.error(
                        request, _("Password must be at least 8 characters long.")
                    )
                else:
                    # Update user password
                    user.set_password(new_password)
                    user.save()

                    messages.success(
                        request,
                        _(
                            "Your password has been reset successfully! You can now log in with your new password."
                        ),
                    )
                    return redirect("auth_app:login")

    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        pass

    return render(request, "auth_app/reset_password.html", context)


# EOF
