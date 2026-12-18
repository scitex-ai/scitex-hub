"""A failed alert email shows a short note on the Spend page, never the raw error.

First-researcher journey (2026-12-06, card
hub-journey-spend-alert-raw-mail-error-20261206): the alert list printed the
stored ``email_error`` (an SMTP exception text). The raw error stays in the
logs and on the row for admins; the page says "Email not sent".
"""

import re
from decimal import Decimal

import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db

RAW = "SMTPRecipientsRefused: {'x@example.com': (550, b'5.1.1 mailbox unavailable')}"


def _alert(user, threshold, **fields):
    from apps.infra.spend_app.models import SpendAlert

    return SpendAlert.objects.create(
        user=user,
        period="2099-01",
        threshold=threshold,
        spend_usd=Decimal("1"),
        cap_usd=Decimal("2"),
        **fields,
    )


def _alerts_section(client, user, lang="en"):
    client.force_login(user)
    html = client.get(
        reverse("spend_app:settings"), HTTP_ACCEPT_LANGUAGE=lang
    ).content.decode()
    return re.search(r'(?s)data-spend-section="alerts".*?</div>', html).group(0)


def test_a_failed_alert_email_shows_a_short_note_not_the_raw_error(client, user):
    # Arrange
    from apps.infra.spend_app.services.notify import COVERED_BY_HIGHER_ALERT

    _alert(user, 80, email_error=RAW)
    _alert(user, 50, email_error=COVERED_BY_HIGHER_ALERT)
    # Act
    section = _alerts_section(client, user)
    # Assert
    assert (
        "SMTP" in section,
        "mailbox" in section,
        COVERED_BY_HIGHER_ALERT in section,
        section.count("Email not sent"),
    ) == (False, False, False, 1)


def test_email_state_reads_sent_covered_failed_and_none(user):
    # Arrange
    from django.utils import timezone

    from apps.infra.spend_app.services.notify import COVERED_BY_HIGHER_ALERT

    rows = [
        _alert(user, 100, emailed_at=timezone.now()),
        _alert(user, 80, email_error=RAW),
        _alert(user, 50, email_error=COVERED_BY_HIGHER_ALERT),
    ]
    # Act
    states = [row.email_state for row in rows]
    # Assert
    assert states == ["sent", "failed", "covered"]


def test_a_failed_send_logs_the_raw_error(user, settings, caplog):
    # Arrange
    from apps.infra.spend_app.services.notify import send_account_email

    settings.EMAIL_BACKEND = (
        "tests.apps.spend_app.test_spend_alert_mail_note.FailingBackend"
    )
    # Act
    with caplog.at_level("ERROR"):
        error = send_account_email(user, "subject", "body")
    # Assert
    assert (error.startswith("SMTPException"), "relay refused" in caplog.text) == (
        True,
        True,
    )


class FailingBackend:
    def __init__(self, *args, **kwargs):
        pass

    def send_messages(self, messages):
        import smtplib

        raise smtplib.SMTPException("relay refused")
