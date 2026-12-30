"""What the scan of project files finds: remembered, held, and told to the owner.

Real projects on disk, a real server speaking clamd's protocol, real rows and
Django's own mail outbox.
"""

# ruff: noqa: F811  (a test names a fixture by its argument)
import os
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.infra.project_app.models import FileFinding, Project
from apps.infra.project_app.services.file_findings import findings_of
from apps.infra.project_app.services.file_scan import sweep
from tests.apps.project_app.services._fixtures.clamd import EICAR, FOUND
from tests.apps.project_app.services._fixtures.scan import (  # noqa: F401
    clamd,
    make_project,
    owner,
    project,
    root,
)

pytestmark = pytest.mark.django_db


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


@pytest.mark.parametrize("visibility, told", [("public", True), ("private", False)])
def test_the_owner_of_a_public_project_is_told_about_the_git_server(
    clamd, project, root, visibility, told
):
    # Arrange
    Project.objects.filter(pk=project.pk).update(visibility=visibility)
    (root / "tool.exe").write_bytes(EICAR)
    # Act
    sweep()
    # Assert
    assert ("still open it on our Git server" in mail.outbox[0].body) is told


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
