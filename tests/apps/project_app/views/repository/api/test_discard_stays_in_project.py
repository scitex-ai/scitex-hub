"""Discard works on the project's own files, and on nothing else."""

from __future__ import annotations

import json
import subprocess

import pytest
from django.contrib.auth.models import User
from django.test import RequestFactory

from apps.infra.project_app.models import Project
from apps.infra.project_app.views.repository.api.git_commit import api_git_discard

pytestmark = [pytest.mark.django_db, pytest.mark.security]

NEW = ("new.txt", "folder", "link")


@pytest.fixture
def lab(settings, tmp_path):
    """A signed-in owner, a real repository, and a folder beside it."""
    settings.BASE_DIR = tmp_path / "base"
    owner = User.objects.create_user(username="dc-owner", password=None)
    Project.objects.create(slug="lab", owner=owner, name="lab")
    repo = settings.BASE_DIR / "data" / "users" / "dc-owner" / "proj" / "lab"
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    beside = repo.parent / "beside"
    beside.mkdir()
    (beside / "kept.txt").write_text("kept")
    return owner, repo, beside


def _discard(owner, path):
    request = RequestFactory().post(
        "/", json.dumps({"paths": [path]}), content_type="application/json"
    )
    request.user = owner
    return json.loads(api_git_discard(request, "dc-owner", "lab").content)


@pytest.mark.parametrize(
    "path",
    [
        "../beside",
        "../beside/kept.txt",
        "sub/../../beside",
        ".",
        "..",
        "link/kept.txt",
    ],
)
def test_a_path_outside_the_project_is_left_alone(lab, path):
    # Arrange
    owner, repo, beside = lab
    (repo / "link").symlink_to(beside)
    # Act
    answer = _discard(owner, path)
    # Assert
    kept = (beside / "kept.txt").exists() and repo.exists()
    assert (answer["success"], kept) == (False, True)


def test_an_absolute_path_is_left_alone(lab):
    # Arrange
    owner, _, beside = lab
    # Act
    answer = _discard(owner, str(beside / "kept.txt"))
    # Assert
    assert (answer["success"], (beside / "kept.txt").exists()) == (False, True)


def test_a_new_file_folder_or_link_is_discarded(lab):
    # Arrange
    owner, repo, beside = lab
    (repo / "new.txt").write_text("x")
    (repo / "folder").mkdir()
    (repo / "folder" / "a.txt").write_text("x")
    (repo / "link").symlink_to(beside)
    # Act
    answers = [_discard(owner, name)["success"] for name in NEW]
    # Assert
    left = [p.name for p in repo.iterdir() if p.name in NEW]
    kept = (beside / "kept.txt").exists()
    assert (answers, left, kept) == ([True] * 3, [], True)
