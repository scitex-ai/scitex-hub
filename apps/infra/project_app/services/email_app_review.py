"""App-review mails (submission received, review decision)."""

import logging

from django.conf import settings
from django.core.mail import send_mail

from .email_common import EMAIL_HEADER_ICON_URL, SITE_URL  # noqa: F401

logger = logging.getLogger(__name__)


class AppReviewEmails:
    """Mixin for :class:`EmailService`: the app store review notifications."""

    @staticmethod
    def send_app_submission_received(user, module_name):
        """Send confirmation email when an app is submitted for review."""
        try:
            subject = "SciTeX - App Submission Received"
            html_message = f"""
            <!DOCTYPE html>
            <html>
            <body>
            <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
                <div style="text-align: left; margin-bottom: 30px;">
                    <img src="{EMAIL_HEADER_ICON_URL}" alt="SciTeX" width="48" height="48" style="height: 48px; width: 48px; margin-bottom: 20px;">
                    <h2 style="margin-top: 20px;">App Submission Received</h2>
                </div>
                <div style="background: #f8f9fa; padding: 20px; border-radius: 8px; margin-bottom: 20px;">
                    <p>Hi {user.first_name or user.username},</p>
                    <p>Your app <strong>{module_name}</strong> has been submitted for review.</p>
                    <p>Our team will review your submission and you'll receive a notification once a decision is made. This usually takes 1-3 business days.</p>
                </div>
                <div style="margin-top: 30px; padding-top: 20px; border-top: 1px solid #dee2e6; color: #666; font-size: 14px;">
                    <p>This is an automated message from SciTeX Hub.</p>
                </div>
            </div>
            </body>
            </html>
            """
            plain_message = f"""
            SciTeX - App Submission Received

            Hi {user.first_name or user.username},

            Your app {module_name} has been submitted for review.
            Our team will review your submission and you'll receive a notification
            once a decision is made. This usually takes 1-3 business days.

            This is an automated message from SciTeX Hub.
            """
            send_mail(
                subject=subject,
                message=plain_message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                html_message=html_message,
                fail_silently=True,
            )
            logger.info(f"App submission email sent to {user.email} for {module_name}")
        except Exception as e:
            logger.error(f"Error sending submission email to {user.email}: {e}")

    @staticmethod
    def send_app_review_complete(user, module_name, status, note=""):
        """Send notification email when an app review decision is made."""
        try:
            status_labels = {
                "approved": (
                    "Approved",
                    "#28a745",
                    "Your app is now live in the App Store!",
                ),
                "rejected": (
                    "Rejected",
                    "#dc3545",
                    "Unfortunately, your app did not pass review.",
                ),
                "changes_requested": (
                    "Changes Requested",
                    "#ffc107",
                    "Please address the reviewer's feedback and resubmit.",
                ),
            }
            label, color, description = status_labels.get(
                status, (status.title(), "#6c757d", "")
            )
            note_html = (
                f'<div style="background: #fff3cd; padding: 12px; border-radius: 4px; margin-top: 12px;"><strong>Reviewer note:</strong><br>{note}</div>'
                if note
                else ""
            )

            subject = f"SciTeX - App Review: {label}"
            html_message = f"""
            <!DOCTYPE html>
            <html>
            <body>
            <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
                <div style="text-align: left; margin-bottom: 30px;">
                    <img src="{EMAIL_HEADER_ICON_URL}" alt="SciTeX" width="48" height="48" style="height: 48px; width: 48px; margin-bottom: 20px;">
                    <h2 style="margin-top: 20px;">App Review Complete</h2>
                </div>
                <div style="background: #f8f9fa; padding: 20px; border-radius: 8px; margin-bottom: 20px;">
                    <p>Hi {user.first_name or user.username},</p>
                    <p>Your app <strong>{module_name}</strong> has been reviewed.</p>
                    <div style="display: inline-block; background: {color}; color: white; padding: 6px 16px; border-radius: 4px; font-weight: bold; margin: 8px 0;">
                        {label}
                    </div>
                    <p>{description}</p>
                    {note_html}
                </div>
                <div style="margin-top: 30px; padding-top: 20px; border-top: 1px solid #dee2e6; color: #666; font-size: 14px;">
                    <p>This is an automated message from SciTeX Hub.</p>
                </div>
            </div>
            </body>
            </html>
            """
            note_plain = f"\nReviewer note: {note}" if note else ""
            plain_message = f"""
            SciTeX - App Review: {label}

            Hi {user.first_name or user.username},

            Your app {module_name} has been reviewed.
            Status: {label}
            {description}{note_plain}

            This is an automated message from SciTeX Hub.
            """
            send_mail(
                subject=subject,
                message=plain_message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                html_message=html_message,
                fail_silently=True,
            )
            logger.info(f"App review email sent to {user.email}: {status}")
        except Exception as e:
            logger.error(f"Error sending review email to {user.email}: {e}")
