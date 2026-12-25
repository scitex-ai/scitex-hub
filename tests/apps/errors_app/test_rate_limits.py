"""An error storm cannot fill the database or the mailbox."""

from __future__ import annotations

import uuid

import pytest

from .conftest import raise_and_log

pytestmark = pytest.mark.django_db


def _counts():
    from apps.infra.errors_app.models import ErrorEvent, ErrorGroup

    return ErrorGroup.objects.count(), ErrorEvent.objects.count()


def test_a_storm_of_one_error_is_one_group_with_one_sample(capture):
    # Arrange
    # Act
    for _ in range(300):
        raise_and_log(capture, RuntimeError("base container not found"))
    # Assert
    from apps.infra.errors_app.models import ErrorGroup

    assert _counts() == (1, 1) and ErrorGroup.objects.get().count == 300


def test_a_storm_of_one_error_sends_one_mail(capture):
    # Arrange
    from django.core import mail

    # Act
    for _ in range(300):
        raise_and_log(capture, RuntimeError("base container not found"))
    # Assert
    assert len(mail.outbox) == 1


def test_a_batch_of_identical_events_is_coalesced(store_settings):
    # Arrange
    import logging

    from apps.infra.errors_app.event import build_event
    from apps.infra.errors_app.ingest import record_events
    from apps.infra.errors_app.models import ErrorGroup

    record = logging.LogRecord("x", logging.ERROR, __file__, 1, "same", (), None)
    events = [build_event(record) for _ in range(1000)]
    # Act
    record_events(events)
    # Assert
    assert ErrorGroup.objects.get().count == 1000


def test_samples_are_capped_per_group(store_settings, capture):
    # Arrange
    from apps.infra.errors_app.models import ErrorEvent

    store_settings.ERRORS_SAMPLE_INTERVAL_SECONDS = 0
    store_settings.ERRORS_SAMPLES_PER_GROUP = 5
    # Act
    for _ in range(20):
        raise_and_log(capture, RuntimeError("same"))
    # Assert
    assert ErrorEvent.objects.count() == 5


def test_new_fingerprints_beyond_the_hourly_cap_go_to_one_storm_group(
    store_settings,
):
    # Arrange
    import logging

    from apps.infra.errors_app.event import build_event
    from apps.infra.errors_app.ingest import record_events
    from apps.infra.errors_app.models import ErrorGroup

    store_settings.ERRORS_NEW_GROUPS_PER_HOUR = 10
    events = []
    for _ in range(50):
        # A bug that embeds a fresh random token in its exception TYPE path is
        # the worst case: every event is a new fingerprint.
        ev = build_event(
            logging.LogRecord("x", logging.ERROR, __file__, 1, "m", (), None)
        )
        ev["fingerprint"] = uuid.uuid4().hex * 2
        events.append(ev)
    # Act
    record_events(events)
    # Assert
    storm = ErrorGroup.objects.get(title__startswith="Error storm: new-fingerprint cap")
    assert (ErrorGroup.objects.count(), storm.count) == (11, 40)


def test_queue_overflow_is_counted_not_lost_silently(store_settings):
    # Arrange
    from apps.infra.errors_app.ingest import record_events
    from apps.infra.errors_app.models import ErrorGroup

    # Act
    record_events([], dropped=123)
    # Assert
    storm = ErrorGroup.objects.get(title__startswith="Error storm: events dropped")
    assert storm.count == 123


def test_a_full_capture_queue_drops_and_counts(store_settings):
    # Arrange
    from apps.infra.errors_app.handler import _Writer

    class _Blocked(_Writer):
        def _run(self):  # never drains, so the queue fills
            return None

    writer = _Blocked(maxsize=3, on_failure=lambda exc, n: None)
    # Act
    for _ in range(10):
        writer.submit({"fingerprint": "x"})
    # Assert
    assert writer.take_dropped() == 7


def test_immediate_mails_are_capped_per_hour(capture, store_settings):
    # Arrange
    from django.core import mail

    store_settings.ERRORS_NOTIFY_PER_HOUR = 3
    # Act
    for i in range(10):
        exc_type = type(f"DistinctError{i}", (Exception,), {})
        raise_and_log(capture, exc_type("new bug"))
    # Assert
    assert len(mail.outbox) == 3
