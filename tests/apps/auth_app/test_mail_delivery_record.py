#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Account mail: retry transient failures, record every outcome durably.

scitex-hub#1234 follow-up (2026-12-04). The 2026-08..11 signup-verification
outage (SMTP 535) could only be inferred from the funnel: the send failures
were in log files that the next rebuild replaced. These tests guard:

  1. Transient failures (dropped connection, timeout, SMTP 4xx) are retried;
     permanent ones (535 login refused, 550 recipient refused) are not.
  2. Every send outcome becomes a MailDeliveryAttempt row with a reason and
     SMTP code, the recipient's DOMAIN only, never the address.
  3. The hourly probe records a refused login and logs it as CRITICAL.
  4. ``check_mail_delivery`` reports recorded outcomes and can fail on them.

Backends are real Django email backends chosen through EMAIL_BACKEND, the same
mechanism production uses. Disposable example.com addresses only.
"""

from __future__ import annotations

import logging
import smtplib
import socket

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.core.mail.backends.locmem import EmailBackend as LocmemBackend
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.urls import reverse

from apps.infra.auth_app.mail_delivery import (
    classify_send_error,
    deliver,
    probe_and_record,
    recent_summary,
)
from apps.infra.auth_app.models import MailDeliveryAttempt, UserProfile

LOCMEM = "django.core.mail.backends.locmem.EmailBackend"
FLAKY = f"{__name__}.FlakyOnceBackend"
REFUSING = f"{__name__}.RefusingLoginBackend"
PASSWORD = "Gx7-quiet-harbour-42"  # pragma: allowlist secret
ADDRESS = "new.person@example.com"


class FlakyOnceBackend(LocmemBackend):
    """Drops the connection on the first send of each test, then delivers."""

    failures_left = 0

    def send_messages(self, messages):
        if FlakyOnceBackend.failures_left > 0:
            FlakyOnceBackend.failures_left -= 1
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
        return super().send_messages(messages)


class RefusingLoginBackend(LocmemBackend):
    """Answers like prod did from 2026-08 to 2026-11: 535 at login."""

    def open(self):
        raise smtplib.SMTPAuthenticationError(535, b"5.7.8 auth failed for secret-user")

    def send_messages(self, messages):
        self.open()


def _send_code():
    from apps.infra.project_app.services.email_service import EmailService

    return EmailService.send_otp_email(
        email=ADDRESS, otp_code="123456", verification_type="signup"
    )


@pytest.fixture(autouse=True)
def _no_backoff():
    with override_settings(SCITEX_HUB_MAIL_SEND_BACKOFF_SECONDS=0):
        yield


# ---------------------------------------------------------------------------
# 1. Classification (no database).
# ---------------------------------------------------------------------------


def test_a_refused_login_is_permanent():
    # Arrange
    exc = smtplib.SMTPAuthenticationError(535, b"no")
    # Act
    transient, reason, code = classify_send_error(exc)
    # Assert
    assert (transient, reason, code) == (False, "login refused", 535)


def test_a_dropped_connection_is_transient():
    # Arrange
    exc = smtplib.SMTPServerDisconnected("closed")
    # Act
    transient, _reason, _code = classify_send_error(exc)
    # Assert
    assert transient is True


def test_a_timeout_is_transient():
    # Arrange
    exc = socket.timeout("timed out")
    # Act
    transient, reason, _code = classify_send_error(exc)
    # Assert
    assert (transient, reason) == (True, "timeout")


def test_an_smtp_4xx_is_transient():
    # Arrange
    exc = smtplib.SMTPDataError(421, b"try later")
    # Act
    transient, _reason, code = classify_send_error(exc)
    # Assert
    assert (transient, code) == (True, 421)


def test_a_refused_mailbox_is_permanent():
    # Arrange
    exc = smtplib.SMTPRecipientsRefused({ADDRESS: (550, b"no such user")})
    # Act
    transient, reason, code = classify_send_error(exc)
    # Assert
    assert (transient, reason, code) == (False, "recipient refused", 550)


# ---------------------------------------------------------------------------
# 2. deliver(): retry and record.
# ---------------------------------------------------------------------------


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND=FLAKY)
def test_a_dropped_connection_is_retried_and_the_code_arrives():
    # Arrange
    FlakyOnceBackend.failures_left = 1
    mail.outbox = []
    # Act
    ok, _message = _send_code()
    # Assert
    assert ok and len(mail.outbox) == 1


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND=FLAKY)
def test_a_retried_send_is_recorded_once_as_sent_on_the_second_try():
    # Arrange
    FlakyOnceBackend.failures_left = 1
    # Act
    _send_code()
    # Assert
    assert list(MailDeliveryAttempt.objects.values_list("ok", "tries")) == [(True, 2)]


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND=FLAKY)
def test_retries_stop_at_the_configured_budget():
    # Arrange
    FlakyOnceBackend.failures_left = 5
    # Act
    ok, _message = _send_code()
    # Assert: one retry by default, so two tries, then a recorded failure.
    row = MailDeliveryAttempt.objects.get()
    assert (ok, row.ok, row.tries, row.reason) == (
        False,
        False,
        2,
        "server disconnected",
    )


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND=REFUSING)
def test_a_refused_login_is_not_retried():
    # Arrange: the backend and settings selected above
    # Act
    _send_code()
    # Assert
    assert MailDeliveryAttempt.objects.get().tries == 1


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND=REFUSING)
def test_a_refused_login_is_recorded_with_its_reason_and_code():
    # Arrange: the backend and settings selected above
    # Act
    _send_code()
    # Assert
    row = MailDeliveryAttempt.objects.get()
    assert (row.purpose, row.ok, row.reason, row.smtp_code) == (
        "signup",
        False,
        "login refused",
        535,
    )


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND=REFUSING)
def test_the_record_keeps_the_domain_and_never_the_address():
    # Arrange: the backend and settings selected above
    # Act
    _send_code()
    # Assert
    row = MailDeliveryAttempt.objects.values().get()
    assert row["recipient_domain"] == "example.com" and not any(
        ADDRESS in str(v) or "secret-user" in str(v) for v in row.values()
    )


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND=REFUSING)
def test_a_failed_send_is_logged_at_error_with_its_reason(caplog):
    # Arrange: the backend and settings selected above
    # Act
    with caplog.at_level(logging.ERROR, logger="apps.infra.auth_app.mail_delivery"):
        _send_code()
    # Assert
    assert any(
        "MAIL DELIVERY FAILED" in r.getMessage() and "SMTP 535" in r.getMessage()
        for r in caplog.records
    )


@pytest.mark.django_db
def test_a_send_that_reports_zero_messages_is_a_recorded_failure():
    # Arrange: the backend and settings selected above
    # Act
    result = deliver(lambda: 0, purpose="signup", recipient=ADDRESS)
    # Assert
    assert (result.ok, MailDeliveryAttempt.objects.get().ok) == (False, False)


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND=REFUSING)
def test_a_signup_whose_code_cannot_be_sent_leaves_a_failed_record(client):
    # Arrange
    cache.clear()
    # Act
    client.post(
        reverse("auth_app:signup"),
        {
            "username": "mail_refused_probe",
            "email": ADDRESS,
            "password": PASSWORD,
            "agree_terms": "on",
        },
    )
    # Assert
    assert list(
        MailDeliveryAttempt.objects.values_list("purpose", "ok", "smtp_code")
    ) == [("signup", False, 535)]


# ---------------------------------------------------------------------------
# 3. The hourly probe.
# ---------------------------------------------------------------------------


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND=REFUSING)
def test_the_probe_records_a_refused_login():
    # Arrange: the backend and settings selected above
    # Act
    probe_and_record()
    # Assert
    row = MailDeliveryAttempt.objects.get()
    assert (row.purpose, row.ok, row.smtp_code) == ("probe", False, 535)


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND=REFUSING)
def test_the_probe_logs_a_refused_login_as_critical(caplog):
    # Arrange: the backend and settings selected above
    # Act
    with caplog.at_level(logging.CRITICAL, logger="apps.infra.auth_app.mail_delivery"):
        probe_and_record()
    # Assert
    assert any(r.levelno == logging.CRITICAL for r in caplog.records)


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND=LOCMEM)
def test_the_probe_task_sends_nothing():
    # Arrange
    from apps.infra.auth_app.tasks import probe_mail_delivery

    mail.outbox = []
    # Act
    result = probe_mail_delivery()
    # Assert
    assert result["ok"] and mail.outbox == []


def test_beat_runs_the_mail_probe_hourly():
    # Arrange
    entry = settings.CELERY_BEAT_SCHEDULE.get("probe-mail-delivery", {})
    # Act
    task, schedule = entry.get("task"), entry.get("schedule")
    # Assert
    assert (task, schedule) == ("apps.infra.auth_app.tasks.probe_mail_delivery", 3600.0)


# ---------------------------------------------------------------------------
# 4. The health check reports the record.
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_recent_summary_counts_sent_and_failed_by_reason():
    # Arrange
    deliver(lambda: 1, purpose="signup", recipient=ADDRESS)
    deliver(lambda: 0, purpose="signup", recipient=ADDRESS)
    # Act
    summary = recent_summary(hours=1)
    # Assert
    assert (summary["sent"], summary["failed"], summary["failed_reasons"]) == (
        1,
        1,
        {"backend accepted 0 messages": 1},
    )


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND=LOCMEM)
def test_command_prints_the_recorded_outcomes(capsys):
    # Arrange
    deliver(lambda: 1, purpose="signup", recipient=ADDRESS)
    # Act
    call_command("check_mail_delivery")
    # Assert
    assert "last 24h: 1 sent, 0 failed" in capsys.readouterr().out


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND=LOCMEM)
def test_command_can_fail_when_the_most_recent_send_failed():
    # Arrange: the login works NOW, but the last real code never went out.
    deliver(lambda: 0, purpose="signup", recipient=ADDRESS)
    # Act
    with pytest.raises(CommandError) as excinfo:
        call_command("check_mail_delivery", "--fail-on-recent-failure")
    # Assert
    assert "most recent recorded send FAILED" in str(excinfo.value)


# ---------------------------------------------------------------------------
# 5. The receivers moved out of models.py still fire.
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_creating_a_user_still_creates_the_auth_profile():
    # Arrange: the backend and settings selected above
    # Act
    user = User.objects.create_user("profile_probe", "p@example.com", PASSWORD)
    # Assert
    assert UserProfile.objects.filter(user=user).exists()
