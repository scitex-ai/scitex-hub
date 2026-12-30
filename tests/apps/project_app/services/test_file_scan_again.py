"""A project's files are scanned again with new signatures, once in a round of days.

Real projects on disk, a real server speaking clamd's protocol, real rows. Time
passes by moving ``FileScan.since`` back.
"""

# ruff: noqa: F811  (a test names a fixture by its argument)
from datetime import timedelta

import pytest
from django.db.models import F
from django.utils import timezone

from apps.infra.project_app.models import FileFinding, FileScan
from apps.infra.project_app.services.file_scan import _turn_has_come, sweep
from tests.apps.project_app.services._fixtures.clamd import EICAR
from tests.apps.project_app.services._fixtures.scan import (  # noqa: F401
    clamd,
    make_project,
    owner,
    project,
    root,
)

pytestmark = pytest.mark.django_db


def _days_pass(days):
    FileScan.objects.update(since=F("since") - timedelta(days=days))


@pytest.fixture
def scanned(clamd, root, settings):
    """One file, scanned; what the server is sent from now on is what counts."""
    settings.SCITEX_HUB_FILE_SCAN_AGAIN_DAYS = 30
    (root / "a.txt").write_bytes(b"one")
    sweep()
    clamd.sent.clear()
    return clamd


def test_after_a_round_a_clean_file_is_sent_again(scanned):
    # Arrange
    _days_pass(31)
    # Act
    sweep()
    # Assert
    assert scanned.sent == [b"one"]


def test_it_is_sent_once_in_a_round(scanned):
    # Arrange
    _days_pass(31)
    sweep()
    # Act
    sweep()
    # Assert
    assert scanned.sent == [b"one"]


def test_zero_days_switch_it_off(scanned, settings):
    # Arrange
    settings.SCITEX_HUB_FILE_SCAN_AGAIN_DAYS = 0
    _days_pass(400)
    # Act
    sweep()
    # Assert
    assert scanned.sent == []


def test_a_round_that_was_cut_off_goes_on_in_the_next_run(scanned, root):
    # Arrange
    (root / "b.txt").write_bytes(b"two")
    sweep()
    scanned.sent.clear()
    _days_pass(31)
    # Act: each run ends after one file of three bytes
    sweep(max_bytes=3)
    sweep(max_bytes=3)
    # Assert
    assert sorted(scanned.sent) == [b"one", b"two"]


def test_scanning_again_stays_within_the_run(scanned):
    # Arrange
    _days_pass(31)
    # Act
    sweep(max_bytes=0)
    # Assert
    assert scanned.sent == []


def test_a_finding_stays_until_its_file_is_scanned_again(clamd, root):
    # Arrange
    (root / "tool.exe").write_bytes(EICAR)
    sweep()
    _days_pass(31)
    # Act
    sweep(max_bytes=0)
    # Assert
    assert FileFinding.objects.count() == 1


def test_the_projects_are_spread_over_the_days(settings):
    # Arrange: all were scanned yesterday
    yesterday = timezone.now() - timedelta(days=1)
    # Act
    today = [pk for pk in range(300) if _turn_has_come(pk, yesterday, 30)]
    # Assert
    assert len(today) == 10


@pytest.mark.parametrize("pk", [1, 17, 30])
def test_no_project_waits_longer_than_the_round(pk):
    # Arrange
    since = timezone.now() - timedelta(days=30)
    # Act
    due = _turn_has_come(pk, since, 30)
    # Assert
    assert due
