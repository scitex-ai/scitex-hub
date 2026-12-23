"""An app's folder is a folder of its project."""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User

from apps.infra.platform_app.services.filevault.storage import (
    FileVault,
    FileVaultError,
)
from apps.infra.project_app.models import Project

pytestmark = [pytest.mark.django_db, pytest.mark.security]


@pytest.fixture
def lab(settings, tmp_path):
    settings.BASE_DIR = tmp_path / "base"
    owner = User.objects.create_user(username="fv-owner", password=None)
    project = Project.objects.create(slug="lab", owner=owner, name="lab")
    root = settings.BASE_DIR / "data" / "users" / "fv-owner" / "proj" / "lab"
    root.mkdir(parents=True, exist_ok=True)
    beside = tmp_path / "beside" / "files"
    beside.mkdir(parents=True)
    (beside / "kept.txt").write_text("kept")
    return owner, project, root, beside


def test_a_file_is_saved_and_read_in_the_project(lab):
    # Arrange
    owner, project, root, _ = lab
    vault = FileVault("notes", project, owner)
    # Act
    saved = vault.save("a/b.txt", "text")
    # Assert
    inside = saved.is_relative_to(root.resolve())
    assert (inside, vault.read("a/b.txt")) == (True, "text")


@pytest.mark.parametrize("linked", ["apps", "apps/notes", "apps/notes/files"])
def test_a_link_out_of_the_project_is_not_followed(lab, linked):
    # Arrange
    owner, project, root, beside = lab
    link = root / linked
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(beside if linked.endswith("files") else beside.parent)
    vault = FileVault("notes", project, owner)
    # Act
    try:
        vault.save("kept.txt", "changed")
        outcome = "saved"
    except FileVaultError:
        outcome = "refused"
    # Assert
    assert (outcome, (beside / "kept.txt").read_text()) == ("refused", "kept")
