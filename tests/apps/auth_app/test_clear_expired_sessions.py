#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The daily beat task deletes expired session rows and keeps live ones.

Sessions persist in ``django_session`` (``cached_db``); Django never deletes
an expired row on its own. Real ORM, real ``clearsessions``; no mocks.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.conf import settings
from django.contrib.sessions.models import Session
from django.utils import timezone

from apps.infra.auth_app.tasks import clear_expired_sessions

pytestmark = pytest.mark.django_db

TASK = "apps.infra.auth_app.tasks.clear_expired_sessions"


def _row(key: str, offset: timedelta) -> None:
    Session.objects.create(
        session_key=key, session_data="", expire_date=timezone.now() + offset
    )


def test_expired_rows_are_deleted():
    # Arrange
    _row("expired-session-row", timedelta(days=-1))
    # Act
    clear_expired_sessions()
    # Assert
    assert not Session.objects.filter(session_key="expired-session-row").exists()


def test_live_rows_are_kept():
    # Arrange
    _row("live-session-row", timedelta(days=1))
    # Act
    clear_expired_sessions()
    # Assert
    assert Session.objects.filter(session_key="live-session-row").exists()


def test_reports_how_many_rows_expired():
    # Arrange
    _row("expired-a", timedelta(days=-1))
    _row("expired-b", timedelta(days=-2))
    # Act
    deleted = clear_expired_sessions()
    # Assert
    assert deleted == 2


def test_beat_runs_it_daily():
    # Arrange
    schedule = settings.CELERY_BEAT_SCHEDULE
    # Act
    tasks = {entry["task"] for entry in schedule.values()}
    # Assert
    assert TASK in tasks
