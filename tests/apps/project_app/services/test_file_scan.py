"""The sweep that sends new and changed project files to ClamAV.

Real projects on disk, a real server speaking clamd's protocol, real rows and
Django's own mail outbox.
"""

# ruff: noqa: F811  (a test names a fixture by its argument)
import logging
import os
import time

import pytest
from django.conf import settings as django_settings
from django.db import connection

from apps.infra.project_app.models import FileScan
from apps.infra.project_app.services import file_scan
from apps.infra.project_app.services.file_scan import sweep
from apps.infra.project_app.tasks import scan_project_files
from tests.apps.project_app.services._fixtures.clamd import EICAR, Clamd
from tests.apps.project_app.services._fixtures.scan import (  # noqa: F401
    clamd,
    make_project,
    owner,
    project,
    root,
)

pytestmark = pytest.mark.django_db


# --- what is scanned --------------------------------------------------------


def test_every_file_is_sent_to_the_scanner(clamd, root):
    # Arrange
    (root / "data").mkdir()
    (root / "a.txt").write_bytes(b"one")
    (root / "data" / "b.csv").write_bytes(b"two")
    # Act
    sweep()
    # Assert
    assert sorted(clamd.sent) == [b"one", b"two"]


def test_an_unchanged_file_is_not_sent_again(clamd, root):
    # Arrange
    (root / "a.txt").write_bytes(b"one")
    sweep()
    # Act
    sweep()
    # Assert
    assert clamd.sent == [b"one"]


def test_a_changed_file_is_sent_again(clamd, root):
    # Arrange
    (root / "a.txt").write_bytes(b"one")
    sweep()
    (root / "a.txt").write_bytes(b"three")
    # Act
    sweep()
    # Assert
    assert clamd.sent == [b"one", b"three"]


def test_a_change_with_the_old_time_set_back_is_sent_again(clamd, root):
    # Arrange
    path = root / "a.txt"
    path.write_bytes(b"one")
    before = path.stat()
    sweep()
    path.write_bytes(b"two")
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    # Act
    sweep()
    # Assert
    assert clamd.sent == [b"one", b"two"]


def test_a_moved_folder_is_sent_again(clamd, root):
    # Arrange
    (root / "old").mkdir()
    (root / "old" / "a.txt").write_bytes(b"one")
    sweep()
    (root / "old").rename(root / "new")
    # Act
    sweep()
    # Assert
    assert clamd.sent == [b"one", b"one"]


def test_git_and_links_are_not_followed(clamd, root, tmp_path):
    # Arrange
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "other.txt").write_bytes(b"not ours")
    (root / ".git").mkdir()
    (root / ".git" / "HEAD").write_bytes(b"ref")
    (root / "file-link").symlink_to(tmp_path / "outside" / "other.txt")
    (root / "folder-link").symlink_to(tmp_path / "outside")
    os.mkfifo(root / "pipe")
    # Act
    sweep()
    # Assert
    assert clamd.sent == []


# --- the bounds of one run --------------------------------------------------


def test_a_run_stops_at_its_bytes_and_the_next_goes_on(clamd, root):
    # Arrange
    for name in "abc":
        (root / name).write_bytes(name.encode() * 10)
    # Act
    counts = [sweep(max_bytes=15)["scanned"] for _ in range(3)]
    # Assert
    assert counts == [2, 1, 0]


def test_a_run_without_time_scans_nothing(clamd, root):
    # Arrange
    (root / "a.txt").write_bytes(b"one")
    # Act
    sweep(seconds=-1)
    # Assert
    assert clamd.sent == []


def test_the_size_of_a_run_is_a_setting(clamd, root, settings):
    # Arrange
    settings.SCITEX_HUB_FILE_SCAN_RUN_MB = 0
    (root / "a.txt").write_bytes(b"one")
    # Act
    sweep()
    # Assert
    assert clamd.sent == []


def test_the_time_of_a_run_is_a_setting(clamd, root, settings):
    # Arrange
    settings.SCITEX_HUB_FILE_SCAN_RUN_SECONDS = -1
    (root / "a.txt").write_bytes(b"one")
    # Act
    sweep()
    # Assert
    assert clamd.sent == []


def test_a_project_whose_walk_took_all_the_time_still_gets_a_little(
    clamd, project, root
):
    # Arrange
    (root / "a.txt").write_bytes(b"one")
    run = file_scan._Run(clamd.address, until=time.monotonic() - 1, bytes_left=100)
    # Act
    file_scan._Turn(project, str(root), run).take()
    # Assert
    assert clamd.sent == [b"one"]


def test_the_project_that_waited_longest_is_first(clamd, owner):
    # Arrange
    for name in ("first", "second"):
        (make_project(owner, name)[1] / "f").write_bytes(name.encode() * 5)
    sweep(max_bytes=1)
    # Act
    sweep(max_bytes=1)
    # Assert
    assert clamd.sent == [b"first" * 5, b"second" * 5]


def test_a_project_with_a_finding_is_first(clamd, owner):
    # Arrange
    held = make_project(owner, "held")[1]
    (held / "tool.exe").write_bytes(EICAR)
    sweep()
    (make_project(owner, "waiting")[1] / "f").write_bytes(b"waiting")
    (held / "tool.exe").rename(held / "other.exe")
    clamd.sent.clear()
    # Act
    sweep()
    # Assert
    assert clamd.sent == [EICAR, b"waiting"]


def test_a_project_with_a_finding_leaves_half_of_the_run_to_the_others(clamd, owner):
    # Arrange
    held = make_project(owner, "held")[1]
    (held / "a.exe").write_bytes(EICAR)
    sweep()
    for name in "bcd":
        (held / name).write_bytes(name.encode() * 100)
    (make_project(owner, "waiting")[1] / "f").write_bytes(b"waiting")
    clamd.sent.clear()
    # Act
    sweep(max_bytes=200)
    # Assert
    assert clamd.sent == [b"b" * 100, b"waiting"]


def test_projects_without_a_folder_are_counted_and_logged_once(clamd, owner, caplog):
    # Arrange
    for name in ("one", "two"):
        make_project(owner, name)[1].rmdir()
    # Act
    with caplog.at_level(logging.WARNING, logger=file_scan.__name__):
        result = sweep()
    # Assert
    said = [r.getMessage() for r in caplog.records if "no folder" in r.getMessage()]
    assert (result["no_folder"], said) == (
        2,
        ["not scanned: 2 projects have no folder that this worker can see"],
    )


def test_two_sweeps_never_run_at_once(clamd, root):
    # Arrange
    (root / "a.txt").write_bytes(b"one")
    # Act
    with file_scan._alone():
        state = sweep()["state"]
    # Assert
    assert (state, clamd.sent) == ("already running", [])


def test_the_next_sweep_runs_after_one_that_ended(clamd, root):
    # Arrange
    sweep()
    # Act
    state = sweep()["state"]
    # Assert
    assert state == "ok"


# --- not scanned is not clean -----------------------------------------------


def test_a_file_over_the_limit_is_written_down_and_not_sent(clamd, root, settings):
    # Arrange
    settings.SCITEX_HUB_FILE_SCAN_MAX_MB = 1
    (root / "big.bin").write_bytes(b"x" * (1024 * 1024 + 1))
    # Act
    sweep()
    # Assert
    why = FileScan.objects.get().not_scanned["big.bin"]["why"]
    assert (why, clamd.sent) == ("larger than 1048576 bytes", [])


def test_a_refused_file_waits_before_it_is_sent_again(clamd, root):
    # Arrange
    clamd.refuses = b"odd"
    (root / "a.txt").write_bytes(b"odd")
    sweep()
    # Act
    sweep()
    # Assert
    assert clamd.sent == [b"odd"]


def test_a_refused_file_is_tried_again_after_a_day(clamd, root):
    # Arrange
    clamd.refuses = b"odd"
    (root / "a.txt").write_bytes(b"odd")
    sweep()
    row = FileScan.objects.get()
    row.not_scanned["a.txt"]["at"] = time.time() - file_scan.TRY_AGAIN - 1
    row.save()
    # Act
    sweep()
    # Assert
    assert clamd.sent == [b"odd", b"odd"]


def test_a_scanner_that_stops_ends_the_run(clamd, root):
    # Arrange
    clamd.dies_on = b"two"
    for name in ("one", "two", "zzz"):
        (root / name).write_bytes(name.encode())
    # Act
    result = sweep()
    # Assert
    why = FileScan.objects.get().not_scanned["two"]["why"]
    assert (result["state"], result["scanned"], why) == (
        "scanner down",
        1,
        "the scanner did not answer",
    )


def test_files_left_by_a_stopped_scanner_are_scanned_by_the_next_run(
    clamd, root, settings
):
    # Arrange
    clamd.dies_on = b"two"
    for name in ("one", "two", "zzz"):
        (root / name).write_bytes(name.encode())
    sweep()
    again = Clamd()
    settings.SCITEX_SECURITY_CLAMD = again.address
    # Act
    sweep()
    again.close()
    # Assert
    assert (again.sent, FileScan.objects.get().not_scanned) == ([b"two", b"zzz"], {})


# --- off by default ---------------------------------------------------------


def test_it_is_off_by_default(clamd, root):
    # Arrange
    (root / "a.txt").write_bytes(b"one")
    # Act
    result = scan_project_files()
    # Assert
    assert (result, clamd.sent) == ({"state": "off"}, [])


def test_the_setting_switches_it_on(clamd, root, settings):
    # Arrange
    settings.SCITEX_HUB_FILE_SCAN_ENABLED = True
    (root / "a.txt").write_bytes(b"one")
    # Act
    scan_project_files()
    # Assert
    assert clamd.sent == [b"one"]


def test_without_a_server_the_log_says_so_once(root, settings, caplog):
    # Arrange
    settings.SCITEX_SECURITY_CLAMD = ""
    # Act
    with caplog.at_level(logging.WARNING, logger=file_scan.__name__):
        for _ in range(3):
            sweep()
    # Assert
    said = [r for r in caplog.records if "names no server" in r.getMessage()]
    assert (len(said), FileScan.objects.count()) == (1, 0)


def test_it_is_on_the_beat_schedule():
    # Arrange
    # Act
    entry = django_settings.CELERY_BEAT_SCHEDULE["scan-project-files"]
    # Assert
    assert entry["task"] == scan_project_files.name


# --- after a rollback -------------------------------------------------------


def test_every_required_column_has_a_database_default():
    # Arrange
    with connection.cursor() as cursor:
        # Act
        cursor.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_name IN ('project_app_filefinding', 'project_app_filescan') "
            "AND is_nullable = 'NO' AND column_default IS NULL "
            "AND is_identity = 'NO' AND column_name <> 'project_id'"
        )
        missing = cursor.fetchall()
    # Assert
    assert missing == []


def test_a_release_without_these_tables_can_delete_a_project(clamd, project, root):
    # Arrange
    (root / "tool.exe").write_bytes(EICAR)
    sweep()
    with connection.cursor() as cursor:
        # Act
        cursor.execute(
            "SELECT count(*) FROM information_schema.table_constraints "
            "WHERE constraint_type = 'FOREIGN KEY' AND table_name IN "
            "('project_app_filefinding', 'project_app_filescan')"
        )
        links = cursor.fetchone()[0]
    # Assert
    assert links == 0


# EOF
