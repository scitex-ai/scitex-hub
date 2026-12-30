"""Short-lived processes keep their last error; the self-test proves the rail."""

from __future__ import annotations

import io
import logging

import pytest
from django.core.management import call_command


@pytest.mark.django_db(transaction=True)
def test_flush_stores_queued_events_before_returning(store_settings):
    # Arrange
    from apps.infra.errors_app.handler import ErrorStoreHandler
    from apps.infra.errors_app.models import ErrorGroup

    logger = logging.getLogger("tests.errors_app.flush")
    logger.propagate = False
    handler = ErrorStoreHandler(synchronous=False, enabled=True)
    logger.addHandler(handler)
    try:
        logger.error("logged just before the process exits")
        # Act
        handler.flush()
    finally:
        logger.removeHandler(handler)
    # Assert
    assert ErrorGroup.objects.filter(
        title="logged just before the process exits"
    ).exists()


@pytest.fixture
def rail(store_settings):
    """scitex.errors wired to the store, as LOGGING wires it in deployments."""
    from apps.infra.errors_app.handler import ErrorStoreHandler

    logger = logging.getLogger("scitex.errors")
    handler = ErrorStoreHandler(synchronous=True, enabled=True)
    logger.addHandler(handler)
    yield logger
    logger.removeHandler(handler)


@pytest.mark.django_db
def test_selftest_reports_the_stored_group_as_scrubbed(rail):
    # Arrange
    out = io.StringIO()
    # Act
    call_command("errors_selftest", stdout=out)
    # Assert
    assert "scrubbed   yes (0 planted values stored)" in out.getvalue()


@pytest.mark.django_db
def test_selftest_creates_one_group_and_one_new_group_mail(rail):
    # Arrange
    from django.core import mail

    from apps.infra.errors_app.models import ErrorGroup

    # Act
    call_command("errors_selftest", stdout=io.StringIO())
    # Assert
    assert (ErrorGroup.objects.count(), len(mail.outbox)) == (1, 1)


@pytest.mark.django_db
def test_a_second_selftest_run_finds_the_existing_group(rail):
    """Every run is the same bug, so run two must not report 'no group stored'."""
    # Arrange
    call_command("errors_selftest", stdout=io.StringIO())
    out = io.StringIO()
    # Act
    call_command("errors_selftest", stdout=out)
    # Assert
    assert "existing group, count 1 -> 2" in out.getvalue()
