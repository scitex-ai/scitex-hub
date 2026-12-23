"""The sweep that sends new and changed project files to ClamAV.

Real projects on disk, a real server speaking clamd's protocol, real rows and
Django's own mail outbox.
"""

import logging
import os
import time
from datetime import timedelta
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.db import connection
from django.utils import timezone

from apps.infra.project_app.models import FileFinding, FileScan, Project
from apps.infra.project_app.services import file_scan
from apps.infra.project_app.services.file_findings import findings_of
from apps.infra.project_app.services.file_scan import sweep
from apps.infra.project_app.tasks import scan_project_files
from tests.apps.project_app.services._fixtures.clamd import EICAR, FOUND, Clamd

pytestmark = pytest.mark.django_db


@pytest.fixture
def clamd(settings):
    server = Clamd()
    settings.SCITEX_SECURITY_CLAMD = server.address
    yield server
    server.close()


@pytest.fixture
def owner(settings, tmp_path):
    settings.BASE_DIR = tmp_path
    cache.clear()
    return User.objects.create_user("scan-owner", "owner@example.org", "x")


def make_project(owner, name):
    """A project and its directory, empty."""
    row = Project.objects.create(name=name, slug=name, owner=owner)
    root = Path(django_settings.BASE_DIR) / f"data/users/{owner.username}/proj/{name}"
    root.mkdir(parents=True, exist_ok=True)
    for path in sorted(root.rglob("*"), reverse=True):
        path.rmdir() if path.is_dir() else path.unlink()
    return row, root


@pytest.fixture
def project(owner):
    return make_project(owner, "paper")[0]


@pytest.fixture
def root(owner, project):
    return Path(django_settings.BASE_DIR) / "data/users/scan-owner/proj/paper"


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


# --- findings ---------------------------------------------------------------


def test_a_finding_is_remembered_by_name(clamd, project, root):
    # Arrange
    (root / "tool.exe").write_bytes(EICAR)
    # Act
    sweep()
    # Assert
    assert [(f.path, f.name) for f in findings_of(project)] == [("tool.exe", FOUND)]


def test_a_file_name_that_is_not_text_is_remembered(clamd, project, root):
    # Arrange
    (root / os.fsdecode(b"\xff\xfe.exe")).write_bytes(EICAR)
    # Act
    sweep()
    # Assert
    assert [os.fsencode(f.path) for f in findings_of(project)] == [b"\xff\xfe.exe"]


def test_a_changed_file_keeps_its_finding_until_it_is_scanned(clamd, project, root):
    # Arrange
    (root / "tool.exe").write_bytes(EICAR)
    sweep()
    # Act
    (root / "tool.exe").write_bytes(b"clean now")
    # Assert
    assert [f.path for f in findings_of(project)] == ["tool.exe"]


def test_a_deleted_file_has_no_current_finding(clamd, project, root):
    # Arrange
    (root / "tool.exe").write_bytes(EICAR)
    sweep()
    # Act
    (root / "tool.exe").unlink()
    # Assert
    assert findings_of(project) == []


def test_a_file_written_to_while_it_was_read_keeps_its_finding(clamd, project, root):
    # Arrange
    path = root / "tool.exe"
    path.write_bytes(EICAR)
    sweep()
    path.write_bytes(b"clean now")
    clamd.on_sent = lambda: path.write_bytes(b"other bytes")
    # Act
    sweep()
    # Assert
    assert [f.path for f in findings_of(project)] == ["tool.exe"]


def test_a_changed_file_that_is_too_large_keeps_its_finding(
    clamd, project, root, settings
):
    # Arrange
    (root / "tool.exe").write_bytes(EICAR)
    sweep()
    settings.SCITEX_HUB_FILE_SCAN_MAX_MB = 1
    (root / "tool.exe").write_bytes(b"x" * (1024 * 1024 + 1))
    # Act
    sweep()
    # Assert
    assert [f.path for f in findings_of(project)] == ["tool.exe"]


def test_a_changed_file_that_is_refused_keeps_its_finding(clamd, project, root):
    # Arrange
    (root / "tool.exe").write_bytes(EICAR)
    sweep()
    clamd.refuses = b"odd"
    (root / "tool.exe").write_bytes(b"odd")
    # Act
    sweep()
    # Assert
    assert [f.path for f in findings_of(project)] == ["tool.exe"]


def test_a_changed_file_that_cannot_be_read_keeps_its_finding(clamd, project, root):
    # Arrange
    (root / "tool.exe").write_bytes(EICAR)
    sweep()
    (root / "tool.exe").write_bytes(b"clean now")
    (root / "tool.exe").chmod(0)
    # Act
    sweep()
    # Assert
    assert [f.path for f in findings_of(project)] == ["tool.exe"]


def test_a_moved_file_is_held_again_after_the_next_run(clamd, project, root):
    # Arrange
    (root / "tool.exe").write_bytes(EICAR)
    sweep()
    (root / "tool.exe").rename(root / "other.exe")
    # Act
    sweep()
    # Assert
    assert [f.path for f in findings_of(project)] == ["other.exe"]


def test_a_file_found_clean_loses_its_finding(clamd, root):
    # Arrange
    (root / "tool.exe").write_bytes(EICAR)
    sweep()
    (root / "tool.exe").write_bytes(b"clean now")
    # Act
    sweep()
    # Assert
    assert FileFinding.objects.count() == 0


def test_a_deleted_file_loses_its_finding(clamd, root):
    # Arrange
    (root / "tool.exe").write_bytes(EICAR)
    sweep()
    (root / "tool.exe").unlink()
    # Act
    sweep()
    # Assert
    assert FileFinding.objects.count() == 0


def test_a_finding_stays_when_a_folder_cannot_be_read(clamd, root):
    # Arrange
    folder = root / "tools"
    folder.mkdir()
    (folder / "tool.exe").write_bytes(EICAR)
    sweep()
    folder.chmod(0)
    # Act
    sweep()
    folder.chmod(0o755)
    # Assert
    assert FileFinding.objects.count() == 1


# --- the owner is told ------------------------------------------------------


def test_the_owner_is_told_the_file_and_the_finding(clamd, root):
    # Arrange
    (root / "tool.exe").write_bytes(EICAR)
    # Act
    sweep()
    # Assert
    message = mail.outbox[0]
    assert (message.to, f"tool.exe: {FOUND}" in message.body) == (
        ["owner@example.org"],
        True,
    )


def test_the_owner_is_told_once(clamd, root):
    # Arrange
    (root / "tool.exe").write_bytes(EICAR)
    sweep()
    (root / "tool.exe").write_bytes(EICAR + b" ")
    # Act
    sweep()
    # Assert
    assert len(mail.outbox) == 1


def test_a_file_name_cannot_put_markup_in_the_mail(clamd, root):
    # Arrange
    (root / "<b>x").write_bytes(EICAR)
    # Act
    sweep()
    # Assert
    assert "<b>x" not in mail.outbox[0].alternatives[0][0]


def test_a_mail_that_failed_is_not_tried_again_at_once(clamd, root, settings):
    # Arrange
    (root / "tool.exe").write_bytes(EICAR)
    backend = settings.EMAIL_BACKEND
    settings.EMAIL_BACKEND = "no.such.Backend"
    sweep()
    settings.EMAIL_BACKEND = backend
    # Act
    sweep()
    # Assert
    assert len(mail.outbox) == 0


def test_a_mail_that_failed_is_tried_again_later(clamd, root, settings):
    # Arrange
    (root / "tool.exe").write_bytes(EICAR)
    backend = settings.EMAIL_BACKEND
    settings.EMAIL_BACKEND = "no.such.Backend"
    sweep()
    settings.EMAIL_BACKEND = backend
    FileFinding.objects.update(mail_tried_at=timezone.now() - timedelta(hours=7))
    # Act
    sweep()
    # Assert
    assert len(mail.outbox) == 1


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
