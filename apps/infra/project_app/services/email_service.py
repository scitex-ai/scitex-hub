#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Email services for SciTeX Hub
# ----------------------------------------

import logging

from django.conf import settings
from django.core.mail import send_mail
from django.utils.translation import gettext as _

from .email_app_review import AppReviewEmails
from .email_common import (  # noqa: F401  (re-exported for existing importers)
    CONTACT_EMAIL,
    EMAIL_HEADER_ICON_URL,
    SITE_URL,
)

logger = logging.getLogger(__name__)


def _code_validity_minutes() -> int:
    """The OTP lifetime, read from the model that ENFORCES it (never retyped)."""
    from apps.infra.auth_app.models import CODE_VALIDITY

    return int(CODE_VALIDITY.total_seconds() // 60)


def _verify_page_url(email: str) -> str:
    """Absolute link to the verification page, pre-filled with the address."""
    from urllib.parse import urlencode

    from django.urls import reverse

    base = (getattr(settings, "SITE_URL", "") or SITE_URL).rstrip("/")
    return f"{base}{reverse('auth_app:verify_email')}?{urlencode({'email': email})}"


class EmailService(AppReviewEmails):
    """Service for sending emails including OTP verification"""

    @staticmethod
    def send_email(
        to_email, subject, html_content, plain_content, purpose="project_invite"
    ):
        """Send one HTML + plain-text mail; returns ``(ok, message)``.

        The collaborator and guest invitations called this method, which did
        not exist: every invite mail raised AttributeError, was caught, and
        the owner was told "the email failed" (dev walk, 2026-12-12). Sends
        through the same retrying, recorded path as the verification codes.
        """
        from apps.infra.auth_app.mail_delivery import deliver

        result = deliver(
            lambda: send_mail(
                subject=subject,
                message=plain_content,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[to_email],
                html_message=html_content,
                fail_silently=False,
            ),
            purpose=purpose,
            recipient=to_email,
        )
        if result.ok:
            return True, "Email sent"
        return False, f"Email not sent ({result.reason})"

    @staticmethod
    def send_otp_email(email, otp_code, verification_type="signup"):
        """Send OTP verification email, in the active language."""
        try:
            # Determine email subject and context based on verification type
            if verification_type == "signup":
                subject = _("SciTeX - Verify Your Email Address")
                template_name = "emails/signup_otp.html"
                context = {
                    "otp_code": otp_code,
                    "email": email,
                    "site_name": "SciTeX",
                    "expires_minutes": _code_validity_minutes(),
                    "use_code": _(
                        "Use this verification code to complete your account registration:"
                    ),
                }
            elif verification_type == "password_reset":
                subject = _("SciTeX - Reset Your Password")
                template_name = "emails/password_reset_otp.html"
                context = {
                    "otp_code": otp_code,
                    "email": email,
                    "site_name": "SciTeX",
                    "expires_minutes": _code_validity_minutes(),
                    "use_code": _(
                        "Use this verification code to complete your password reset:"
                    ),
                }
            elif verification_type == "email_change":
                subject = _("SciTeX - Verify Your New Email Address")
                template_name = "emails/email_change_otp.html"
                context = {
                    "otp_code": otp_code,
                    "email": email,
                    "site_name": "SciTeX",
                    "expires_minutes": _code_validity_minutes(),
                    "use_code": _(
                        "Use this verification code to complete your email address change:"
                    ),
                }
            else:
                raise ValueError(f"Unknown verification type: {verification_type}")

            # The page the code is entered on. Signup only: the reset and
            # email-change flows have their own pages. Absolute, from SITE_URL,
            # because a mail client has no base URL to resolve a relative one.
            verify_link_html = verify_link_text = ""
            expiry_hint = _("If the code has expired, request a new one")
            if verification_type == "signup":
                expiry_hint = _(
                    "If the code has expired, request a new one on the "
                    "verification page, or sign in again and a new code is sent"
                )
                verify_url = _verify_page_url(email)
                verify_link_html = (
                    f'<p style="text-align: center;"><a href="{verify_url}">'
                    f"{_('Open the verification page')}</a></p>"
                )
                enter_at = _("Enter it at: %(url)s") % {"url": verify_url}
                verify_link_text = f"\n            {enter_at}\n"

            hello = _("Hi there,")
            important = _("Important:")
            code_expires = _("This code expires in %(minutes)s minutes") % {
                "minutes": context["expires_minutes"]
            }
            do_not_share = _("Do not share this code with anyone")
            not_requested = _(
                "If you didn't request this verification, please ignore this email."
            )
            automated = _("This is an automated message from SciTeX Hub.")

            # Create fallback plain text email if template doesn't exist
            html_message = f"""
            <!DOCTYPE html>
            <html>
            <head>
            </head>
            <body>
            <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
                <div style="text-align: left; margin-bottom: 30px;">
                    <img src="{EMAIL_HEADER_ICON_URL}" alt="SciTeX" width="48" height="48" style="height: 48px; width: 48px; margin-bottom: 20px;">
                    <h2 style="margin-top: 20px;">{_("Email Verification")}</h2>
                </div>

                <div style="background: #f8f9fa; padding: 20px; border-radius: 8px; margin-bottom: 20px;">
                    <p>{hello}</p>
                    <p>{context["use_code"]}</p>

                    <div style="text-align: center; margin: 30px 0;">
                        <div style="display: inline-block; background: #4a6baf; color: white; padding: 15px 30px; border-radius: 8px; font-size: 24px; font-weight: bold; letter-spacing: 3px;">
                            {otp_code}
                        </div>
                    </div>

                    {verify_link_html}
                    <p><strong>{important}</strong></p>
                    <ul>
                        <li>{code_expires}</li>
                        <li>{expiry_hint}</li>
                        <li>{do_not_share}</li>
                    </ul>
                </div>

                <div style="margin-top: 30px; padding-top: 20px; border-top: 1px solid #dee2e6; color: #666; font-size: 14px;">
                    <div style="text-align: center; margin-bottom: 15px;">
                        <img src="{SITE_URL}/static/shared/images/scitex_logos/scitex-icon/scitex-icon-navy-inverted-48x48.png" alt="SciTeX" style="height: 32px; opacity: 0.6;">
                    </div>
                    <p>{not_requested}</p>
                    <p>{automated}</p>
                </div>
            </div>
            </body>
            </html>
            """

            plain_message = f"""
            SciTeX - {_("Email Verification")}

            {hello}

            {context["use_code"]}

            {otp_code}
            {verify_link_text}
            {important}
            - {code_expires}
            - {expiry_hint}
            - {do_not_share}

            {not_requested}

            {automated}
            """

            # Send with a retry on transient failures, and record the outcome
            # durably (scitex-hub#1234 follow-up): a code that never left the
            # building must be countable after the log files are gone.
            from apps.infra.auth_app.mail_delivery import deliver

            result = deliver(
                lambda: send_mail(
                    subject=subject,
                    message=plain_message,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[email],
                    html_message=html_message,
                    fail_silently=False,
                ),
                purpose=verification_type,
                recipient=email,
            )

            if result.ok:
                logger.info(f"OTP email sent for {verification_type}")
                return True, "Verification email sent successfully"
            return False, f"Failed to send verification email ({result.reason})"

        except Exception as e:
            logger.error(f"Error sending OTP email to {email}: {str(e)}")
            return False, f"Error sending email: {str(e)}"

    @staticmethod
    def send_welcome_email(user):
        """Send welcome email after successful verification"""
        try:
            subject = "Welcome to SciTeX - Your Scientific Research Platform"

            html_message = f"""
            <!DOCTYPE html>
            <html>
            <head>
            </head>
            <body>
            <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
                <div style="text-align: left; margin-bottom: 30px;">
                    <img src="{EMAIL_HEADER_ICON_URL}" alt="SciTeX" width="48" height="48" style="height: 48px; width: 48px; margin-bottom: 20px;">
                    <h2 style="margin-top: 20px;">Welcome to Scientific Excellence!</h2>
                </div>

                <div style="background: #f8f9fa; padding: 20px; border-radius: 8px; margin-bottom: 20px;">
                    <p>Hi {user.first_name or user.username},</p>
                    <p>Welcome to SciTeX! Your email has been verified and your account is now active.</p>

                    <div style="margin: 20px 0;">
                        <h3 style="color: #4a6baf;">What you can do now:</h3>
                        <ul>
                            <li><strong>SciTeX-Writer:</strong> Create and manage scientific documents</li>
                            <li><strong>SciTeX-Scholar:</strong> Search and explore scientific literature</li>
                            <li><strong>SciTeX-Code:</strong> Manage your research code and analysis</li>
                            <li><strong>SciTeX-Engine:</strong> AI-powered research assistance</li>
                            <li><strong>SciTeX-Viz:</strong> Create stunning scientific visualizations</li>
                        </ul>
                    </div>

                    <div style="text-align: center; margin: 30px 0;">
                        <a href="{SITE_URL}/dashboard/" style="display: inline-block; background: #4a6baf; color: white; padding: 12px 24px; text-decoration: none; border-radius: 6px; font-weight: bold;">
                            Go to Dashboard
                        </a>
                    </div>
                </div>

                <div style="margin-top: 30px; padding-top: 20px; border-top: 1px solid #dee2e6; color: #666; font-size: 14px;">
                    <div style="text-align: center; margin-bottom: 15px;">
                        <img src="{SITE_URL}/static/shared/images/scitex_logos/scitex-icon/scitex-icon-navy-inverted-48x48.png" alt="SciTeX" style="height: 32px; opacity: 0.6;">
                    </div>
                    <p>Need help getting started? Check out our <a href="{SITE_URL}/docs/">documentation</a> or <a href="{SITE_URL}/contact/">contact support</a>.</p>
                    <p>Happy researching!</p>
                    <p>The SciTeX Team</p>
                </div>
            </div>
            </body>
            </html>
            """

            plain_message = f"""
            Welcome to SciTeX!

            Hi {user.first_name or user.username},

            Welcome to SciTeX! Your email has been verified and your account is now active.

            What you can do now:
            - SciTeX-Writer: Create and manage scientific documents
            - SciTeX-Scholar: Search and explore scientific literature
            - SciTeX-Code: Manage your research code and analysis
            - SciTeX-Engine: AI-powered research assistance
            - SciTeX-Viz: Create stunning scientific visualizations

            Visit your dashboard: {SITE_URL}/dashboard/

            Need help getting started? Check out our documentation at {SITE_URL}/docs/

            Happy researching!
            The SciTeX Team
            """

            result = send_mail(
                subject=subject,
                message=plain_message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                html_message=html_message,
                fail_silently=True,  # Don't fail registration if welcome email fails
            )

            if result:
                logger.info(f"Welcome email sent to {user.email}")
            else:
                logger.warning(f"Failed to send welcome email to {user.email}")

            return result

        except Exception as e:
            logger.error(f"Error sending welcome email to {user.email}: {str(e)}")
            return False

    @staticmethod
    def send_deletion_confirmation_email(user, deletion_date):
        """Send account deletion confirmation email"""
        try:
            subject = "SciTeX Account Deletion Scheduled"

            html_message = f"""
            <!DOCTYPE html>
            <html>
            <head>
            </head>
            <body>
            <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
                <div style="text-align: left; margin-bottom: 30px;">
                    <img src="{EMAIL_HEADER_ICON_URL}" alt="SciTeX" width="48" height="48" style="height: 48px; width: 48px; margin-bottom: 20px;">
                    <h2 style="margin-top: 20px; color: #e74c3c;">Account Deletion Scheduled</h2>
                </div>

                <div style="background: #fff3cd; border: 1px solid #ffeaa7; padding: 20px; border-radius: 8px; margin-bottom: 20px;">
                    <p><strong>Hi {user.first_name or user.username},</strong></p>
                    <p>Your SciTeX account has been scheduled for deletion.</p>

                    <div style="background: #ffffff; padding: 15px; border-radius: 5px; margin: 20px 0;">
                        <p><strong>Deletion Details:</strong></p>
                        <ul>
                            <li><strong>Account:</strong> {user.email}</li>
                            <li><strong>Scheduled Date:</strong> {deletion_date.strftime("%B %d, %Y at %I:%M %p UTC")}</li>
                            <li><strong>Grace Period:</strong> 28 days</li>
                        </ul>
                    </div>

                    <p><strong>What happens next:</strong></p>
                    <ul>
                        <li>Your account will remain active for 28 days</li>
                        <li>You can cancel deletion anytime during this period</li>
                        <li>After 28 days, all your data will be permanently deleted</li>
                        <li>This includes: projects, documents, profile, and all associated data</li>
                    </ul>
                </div>

                <div style="text-align: center; margin: 30px 0;">
                    <a href="{SITE_URL}/dashboard/settings/" style="display: inline-block; background: #e74c3c; color: white; padding: 12px 24px; text-decoration: none; border-radius: 6px; font-weight: bold;">
                        Cancel Deletion
                    </a>
                </div>

                <div style="margin-top: 30px; padding-top: 20px; border-top: 1px solid #dee2e6; color: #666; font-size: 14px;">
                    <div style="text-align: center; margin-bottom: 15px;">
                        <img src="{SITE_URL}/static/shared/images/scitex_logos/scitex-icon/scitex-icon-navy-inverted-48x48.png" alt="SciTeX" style="height: 32px; opacity: 0.6;">
                    </div>
                    <p>If you didn't request this deletion, please log in immediately and cancel it, then change your password.</p>
                    <p>Need help? Contact us at {CONTACT_EMAIL}</p>
                    <p>The SciTeX Team</p>
                </div>
            </div>
            </body>
            </html>
            """

            plain_message = f"""
            SciTeX Account Deletion Scheduled

            Hi {user.first_name or user.username},

            Your SciTeX account has been scheduled for deletion.

            Deletion Details:
            - Account: {user.email}
            - Scheduled Date: {deletion_date.strftime("%B %d, %Y at %I:%M %p UTC")}
            - Grace Period: 28 days

            What happens next:
            - Your account will remain active for 28 days
            - You can cancel deletion anytime during this period
            - After 28 days, all your data will be permanently deleted
            - This includes: projects, documents, profile, and all associated data

            To cancel deletion, visit: {SITE_URL}/dashboard/settings/

            If you didn't request this deletion, please log in immediately and cancel it, then change your password.

            Need help? Contact us at {CONTACT_EMAIL}

            The SciTeX Team
            """

            result = send_mail(
                subject=subject,
                message=plain_message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                html_message=html_message,
                fail_silently=False,
            )

            if result:
                logger.info(f"Account deletion confirmation email sent to {user.email}")
                return True, "Deletion confirmation email sent successfully"
            else:
                logger.error(
                    f"Failed to send deletion confirmation email to {user.email}"
                )
                return False, "Failed to send deletion confirmation email"

        except Exception as e:
            logger.error(
                f"Error sending deletion confirmation email to {user.email}: {str(e)}"
            )
            return False, f"Error sending email: {str(e)}"


# EOF
