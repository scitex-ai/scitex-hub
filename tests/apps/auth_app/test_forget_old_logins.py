"""Login history is kept for one year, as the privacy policy says."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.utils import timezone

from apps.infra.auth_app import tasks
from apps.infra.auth_app.models import LoginHistory

pytestmark = pytest.mark.django_db
TASK = "apps.infra.auth_app.tasks.forget_old_logins"


@pytest.fixture(name="login")
def _login():
    user = User.objects.create_user("login-history-reader")

    def make(days: float) -> int:
        row = LoginHistory.objects.create(user=user, ip_address="192.0.2.1")
        # auto_now_add writes the time of the test.
        LoginHistory.objects.filter(pk=row.pk).update(
            timestamp=timezone.now() - timedelta(days=days)
        )
        return row.pk

    return make


@pytest.mark.parametrize("days, kept", [(0, True), (364, True), (366, False)])
def test_a_login_is_kept_for_one_year(login, days, kept):
    # Arrange
    row = login(days)
    # Act
    tasks.forget_old_logins()
    # Assert
    assert LoginHistory.objects.filter(pk=row).exists() is kept


def test_it_says_how_many_it_forgot(login):
    # Arrange
    for days in (400, 500, 10):
        login(days)
    # Act
    forgotten = tasks.forget_old_logins()
    # Assert
    assert forgotten == 2


def test_more_than_one_part_goes_in_one_run(login, monkeypatch):
    # Arrange
    monkeypatch.setattr(tasks, "LOGIN_PART", 2)
    for days in range(400, 405):
        login(days)
    # Act
    tasks.forget_old_logins()
    # Assert
    assert LoginHistory.objects.count() == 0


def test_a_run_ends_and_leaves_the_newest_for_the_next(login, monkeypatch):
    # Arrange
    monkeypatch.setattr(tasks, "LOGIN_PART", 1)
    monkeypatch.setattr(tasks, "LOGIN_PARTS_PER_RUN", 2)
    rows = {days: login(days) for days in (400, 500, 600)}
    # Act
    tasks.forget_old_logins()
    # Assert
    assert list(LoginHistory.objects.values_list("pk", flat=True)) == [rows[400]]


def test_it_runs_every_day():
    # Arrange
    entries = settings.CELERY_BEAT_SCHEDULE.values()
    # Act
    (entry,) = [entry for entry in entries if entry["task"] == TASK]
    # Assert
    assert entry["schedule"].day_of_week == set(range(7))


def test_the_policy_promises_what_the_setting_does():
    # Arrange
    folder = Path(settings.BASE_DIR) / "apps/infra/public_app/templates/public_app/legal/v2"
    row = "| アクセスログ、ログイン履歴、API の呼び出し記録 | 原則として1年間"
    # Act
    policy = (folder / "privacy_ja.md").read_text(encoding="utf-8")
    # Assert
    assert row in policy and settings.LOGIN_HISTORY_DAYS == 365
