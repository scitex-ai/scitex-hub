#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A failed project creation never shows the exception text (UX audit B2).

The /new/ banner used to print the raw database exception and the whole
failing row (schema, column order, internal ids). It now shows a generic
sentence with a short reference id, and the server log carries the full
exception under the same id.

The failure is real, not simulated: PostgreSQL text cannot hold a NUL byte,
so a description containing one makes ``Project.save()`` raise inside the
view exactly where any database error would. Transactional DB: the Hub runs
in autocommit (no ATOMIC_REQUESTS), so a failed INSERT must not poison the
rest of the request the way a test-wrapping transaction would.
"""

from __future__ import annotations

import logging
import re

import pytest
from django.contrib.auth.models import User

PASSWORD = "pw-1234567890"  # pragma: allowlist secret
SECRET_MARKER = "row-detail-marker-7f3a"
REPORTING_LOGGER = "apps.infra.project_app.views.projects.create_helpers"
REFERENCE = re.compile(r"reference ([0-9a-f]{8})")


@pytest.fixture
def failed_creation(transactional_db, client, settings, tmp_path, caplog):
    """POST a creation that fails in ``Project.save()``; return (html, caplog)."""
    settings.BASE_DIR = tmp_path
    user = User.objects.create_user("b2-user", password=PASSWORD)
    client.force_login(user)
    # The Hub's logging config does not propagate app loggers to the root
    # handler caplog installs, so listen on the reporting logger directly.
    reporter = logging.getLogger(REPORTING_LOGGER)
    reporter.addHandler(caplog.handler)
    try:
        response = client.post(
            "/new/",
            {
                "name": "b2-project",
                "description": f"{SECRET_MARKER}\x00",
                "init_type": "empty",
                "project_type": "local",
                "visibility": "private",
            },
        )
    finally:
        reporter.removeHandler(caplog.handler)
    return response.content.decode(), caplog


@pytest.mark.django_db(transaction=True)
def test_failure_banner_hides_exception_text(failed_creation):
    # Arrange
    html, _caplog = failed_creation
    # Act
    leaked = [word for word in ("0x00", "NUL", "Traceback") if word in html]
    # Assert
    assert leaked == []


@pytest.mark.django_db(transaction=True)
def test_failure_banner_shows_generic_message_with_reference(failed_creation):
    # Arrange
    html, _caplog = failed_creation
    # Act
    match = REFERENCE.search(html)
    # Assert
    assert ("Project creation failed." in html, match is not None) == (True, True)


@pytest.mark.django_db(transaction=True)
def test_server_log_carries_exception_under_the_same_reference(failed_creation):
    # Arrange
    html, caplog = failed_creation
    reference = REFERENCE.search(html).group(1)
    # Act
    logged = [
        record
        for record in caplog.get_records("setup")  # the POST ran in fixture setup
        if reference in record.getMessage() and record.exc_info
    ]
    # Assert
    assert len(logged) >= 1
