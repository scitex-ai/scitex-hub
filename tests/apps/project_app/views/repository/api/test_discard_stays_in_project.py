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


def _git(repo, *args):
    who = ["-c", "user.name=O", "-c", "user.email=o@example.org"]
    subprocess.run(["git", *who, *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def with_work(lab):
    """A commit, and work on top of it that is not saved anywhere else."""
    owner, repo, _ = lab
    (repo / "a.txt").write_text("saved")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "first")
    (repo / "a.txt").write_text("my work")
    (repo / "new.txt").write_text("my new file")
    return owner, repo


def _busy(repo):
    (repo / ".git/index.lock").write_text("")


def _damaged_index(repo):
    (repo / ".git/index").write_text("nonsense")


def _damaged_head(repo):
    (repo / ".git/HEAD").write_text("ref: refs/heads/nowhere\n")


def _unreadable_settings(repo):
    (repo / ".git/config").write_text("[core\n")


def _no_repository(repo):
    (repo / ".git").rename(repo.parent / "moved-away")


@pytest.mark.parametrize("name", ["a.txt", "new.txt"])
@pytest.mark.parametrize(
    "trouble",
    [_busy, _damaged_index, _damaged_head, _unreadable_settings, _no_repository],
    ids=lambda f: f.__name__.strip("_"),
)
def test_when_git_fails_nothing_is_deleted_and_the_answer_says_so(
    with_work, trouble, name
):
    """Every failure once meant "a new file", and the file was deleted."""
    # Arrange
    owner, repo = with_work
    before = (repo / name).read_text()
    trouble(repo)
    # Act
    answer = _discard(owner, name)
    # Assert
    file = repo / name
    kept = file.read_text() if file.exists() else "deleted"
    assert (kept, answer["success"], bool(answer.get("error"))) == (before, False, True)


def test_a_changed_file_comes_back_as_it_was_saved(with_work):
    # Arrange
    owner, repo = with_work
    # Act
    answer = _discard(owner, "a.txt")
    # Assert
    assert (answer["success"], (repo / "a.txt").read_text()) == (True, "saved")


def test_a_new_file_beside_saved_ones_is_discarded(with_work):
    # Arrange
    owner, repo = with_work
    # Act
    answer = _discard(owner, "new.txt")
    # Assert
    assert (answer["success"], (repo / "new.txt").exists()) == (True, False)


@pytest.fixture
def below_another(with_work):
    """The project lost its history, and a folder above it is a repository."""
    owner, repo = with_work
    (repo / ".git").rename(repo.parent.parent / "moved-away")
    _git(repo.parent.parent, "init", "-q")
    _git(repo.parent.parent, "commit", "--allow-empty", "-qm", "of the person")
    return owner, repo


@pytest.mark.parametrize("name", ["a.txt", "new.txt"])
def test_a_repository_above_the_project_does_not_answer_for_it(below_another, name):
    """It does not know the project's files, and they were deleted as new ones."""
    # Arrange
    owner, repo = below_another
    before = (repo / name).read_text()
    # Act
    answer = _discard(owner, name)
    # Assert
    file = repo / name
    kept = file.read_text() if file.exists() else "deleted"
    assert (kept, answer["success"], bool(answer.get("error"))) == (before, False, True)


def test_no_git_command_of_the_hub_goes_above_the_project(below_another):
    # Arrange
    from apps.infra.project_app.views.repository.api.git_utils import run_git_command

    _owner, repo = below_another
    # Act
    done, _out, error = run_git_command(repo, ["log", "--oneline"])
    # Assert
    assert (done, "not a git repository" in error) == (False, True)
