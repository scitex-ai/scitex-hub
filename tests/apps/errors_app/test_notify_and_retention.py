"""Mail on new / regression only (no-reply@ -> ADMINS), digest, retention."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from .conftest import raise_and_log

pytestmark = pytest.mark.django_db


def _group():
    from apps.infra.errors_app.models import ErrorGroup

    return ErrorGroup.objects.get()


def test_a_new_group_mails_the_admins_from_no_reply(capture):
    # Arrange
    from django.core import mail

    # Act
    raise_and_log(capture, ValueError("boom"))
    # Assert
    (message,) = mail.outbox
    assert (message.from_email, message.to) == (
        "no-reply@example.com",
        ["dev@example.com"],
    )


def test_the_new_group_mail_links_the_staff_page(capture):
    # Arrange
    from django.core import mail

    # Act
    raise_and_log(capture, ValueError("boom"))
    # Assert
    assert f"https://hub.example.com/staff/errors/{_group().pk}/" in mail.outbox[0].body


def test_repeats_of_a_known_group_do_not_mail(capture, store_settings):
    # Arrange
    from django.core import mail

    store_settings.ERRORS_SAMPLE_INTERVAL_SECONDS = 0
    raise_and_log(capture, ValueError("boom"))
    # Act
    for _ in range(5):
        raise_and_log(capture, ValueError("boom"))
    # Assert
    assert len(mail.outbox) == 1


def test_a_resolved_group_seen_again_reopens_and_mails_a_regression(capture):
    # Arrange
    from django.core import mail

    from apps.infra.errors_app.models import ErrorGroup

    raise_and_log(capture, ValueError("boom"))
    ErrorGroup.objects.update(
        status=ErrorGroup.Status.RESOLVED, resolved_at=timezone.now()
    )
    # Act
    raise_and_log(capture, ValueError("boom"))
    # Assert
    group = _group()
    assert (
        group.status,
        group.regressed_at is not None,
        len(mail.outbox),
        "REGRESSION" in mail.outbox[-1].subject,
    ) == ("open", True, 2, True)


def test_an_ignored_group_never_mails_or_reopens(capture):
    # Arrange
    from django.core import mail

    from apps.infra.errors_app.models import ErrorGroup

    raise_and_log(capture, ValueError("boom"))
    ErrorGroup.objects.update(status=ErrorGroup.Status.IGNORED)
    # Act
    raise_and_log(capture, ValueError("boom"))
    # Assert
    assert (len(mail.outbox), _group().status) == (1, "ignored")


def test_developer_machines_do_not_mail_by_default(capture, store_settings):
    # Arrange
    from django.core import mail

    del store_settings.ERRORS_NOTIFY_ENABLED
    store_settings.DEBUG = True
    # Act
    raise_and_log(capture, ValueError("boom"))
    # Assert
    assert mail.outbox == []


def test_the_digest_lists_new_groups_and_is_sent_to_the_admins(capture):
    # Arrange
    from django.core import mail

    from apps.infra.errors_app.notify import send_digest

    raise_and_log(capture, ValueError("boom"))
    mail.outbox = []
    # Act
    sent = send_digest()
    # Assert
    assert (sent, "ValueError: boom" in mail.outbox[0].body, mail.outbox[0].to) == (
        True,
        True,
        ["dev@example.com"],
    )


def test_no_digest_on_a_quiet_day(store_settings):
    # Arrange
    from django.core import mail

    from apps.infra.errors_app.notify import send_digest

    # Act
    sent = send_digest()
    # Assert
    assert (sent, mail.outbox) == (False, [])


def test_retention_deletes_what_is_older_than_ninety_days(capture):
    # Arrange
    from apps.infra.errors_app.models import ErrorEvent, ErrorGroup
    from apps.infra.errors_app.tasks import purge_old_errors

    raise_and_log(capture, ValueError("old"))
    raise_and_log(capture, KeyError("recent"))
    old = timezone.now() - timedelta(days=91)
    ErrorGroup.objects.filter(exc_type="ValueError").update(last_seen=old)
    ErrorEvent.objects.filter(group__exc_type="ValueError").update(timestamp=old)
    # Act
    purge_old_errors()
    # Assert
    remaining = (
        list(ErrorGroup.objects.values_list("exc_type", flat=True)),
        ErrorEvent.objects.count(),
    )
    assert remaining == (["KeyError"], 1)


def test_the_degraded_alert_fires_once_per_window(store_settings):
    # Arrange
    from django.core import mail

    from apps.infra.errors_app.handler import ErrorStoreHandler

    handler = ErrorStoreHandler(synchronous=True, enabled=True)
    # Act
    for _ in range(5):
        handler._degraded_alert(ConnectionError("db down"), 1)
    # Assert
    assert len(mail.outbox) == 1 and "degraded" in mail.outbox[0].subject
