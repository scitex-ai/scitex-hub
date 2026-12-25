"""The Sync of the page Repository Health never costs a person a file."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import User

from apps.infra.gitea_app.models import GitAccount
from apps.infra.project_app.models import Project
from apps.infra.project_app.services.repository_health_service import (
    RepositoryHealthChecker,
)

pytestmark = pytest.mark.django_db


def _git(*args) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.org"]
    done = subprocess.run(
        ["git", *who, *map(str, args)], check=True, capture_output=True, text=True
    )
    return done.stdout


@pytest.fixture
def paper(settings, tmp_path):
    """A project that is only files, and its repository on the Git server."""
    settings.BASE_DIR = tmp_path / "hub"
    settings.GITEA_URL = str(tmp_path / "server")
    settings.GITEA_TOKEN = "for-the-tests"  # the service asks for one
    work = tmp_path / "work"
    _git("init", "-q", "-b", "main", work)
    (work / "README.md").write_text("from the repository")
    _git("-C", work, "add", "-A")
    _git("-C", work, "commit", "-qm", "first")
    _git("clone", "-q", "--bare", work, tmp_path / "server/ada/paper.git")
    ada = User.objects.create_user("ada", "ada@example.org")
    folder = tmp_path / "hub/data/users/ada/proj/paper"
    folder.mkdir(parents=True)
    (folder / "results.csv").write_text("the only copy")
    Project.objects.bulk_create([Project(name="paper", slug="paper", owner=ada)])
    checker = RepositoryHealthChecker(ada)
    GitAccount.objects.create(user=ada, account_id=1)
    checker.client = SimpleNamespace(
        get_repository=lambda *args: {"name": args[-1]},
        get_user=lambda name: {"id": 1, "login": name, "is_admin": False},
    )
    return SimpleNamespace(folder=folder, checker=checker, server=tmp_path / "server")


@pytest.mark.parametrize("recorded", ["", "/nowhere/any/more"])
def test_sync_adds_the_history_to_the_files(paper, recorded):
    # Arrange
    Project.objects.update(git_clone_path=recorded)
    # Act
    done, _message = paper.checker.sync_repository("paper")
    # Assert
    kept = (paper.folder / "results.csv").read_text()
    commits = _git("-C", paper.folder, "log", "--format=%s").split()
    assert (done, kept, commits) == (True, "the only copy", ["first"])


def test_sync_commits_nothing_of_the_person(paper):
    # Arrange
    # Act
    paper.checker.sync_repository("paper")
    # Assert
    assert "?? results.csv" in _git("-C", paper.folder, "status", "--short")


def test_a_sync_that_fails_says_so_and_changes_nothing(paper):
    # Arrange
    paper.server.rename(paper.server.with_name("gone"))
    # Act
    done, message = paper.checker.sync_repository("paper")
    # Assert
    names = [p.name for p in paper.folder.iterdir()]
    assert (done, "nothing was changed" in message, names) == (
        False,
        True,
        ["results.csv"],
    )


def _borrowed(folder, tmp_path):
    """The person's own commit, in a repository whose objects lie elsewhere."""
    _git("clone", "-q", "--shared", tmp_path / "work", tmp_path / "shared")
    (tmp_path / "shared/results.csv").write_text("the only copy")
    _git("-C", tmp_path / "shared", "add", "-A")
    _git("-C", tmp_path / "shared", "commit", "-qm", "mine")
    (tmp_path / "shared/.git").rename(folder / ".git")


def _pointer(folder, tmp_path):
    (folder / ".git").write_text(f"gitdir: {tmp_path}/work/.git\n")


def _link(folder, tmp_path):
    (folder / ".git").symlink_to(tmp_path / "work/.git")


def _dangling_link(folder, tmp_path):
    (folder / ".git").symlink_to(tmp_path / "nowhere")


def _damaged_settings(folder, tmp_path):
    _git("clone", "-q", tmp_path / "work", tmp_path / "damaged")
    (tmp_path / "damaged/.git").rename(folder / ".git")
    (folder / ".git/config").write_text("[core\nnonsense")


NOT_OPENED = pytest.mark.parametrize(
    "kind",
    [_borrowed, _pointer, _link, _dangling_link, _damaged_settings],
    ids=lambda f: f.__name__.strip("_"),
)


@NOT_OPENED
def test_sync_replaces_a_history_the_hub_cannot_open(paper, tmp_path, kind):
    # Arrange
    kind(paper.folder, tmp_path)
    # Act
    done, _message = paper.checker.sync_repository("paper")
    # Assert
    kept = (paper.folder / "results.csv").read_text()
    commits = _git("-C", paper.folder, "log", "--format=%s").split()
    names = sorted(p.name for p in paper.folder.iterdir())
    assert (done, kept, commits, names) == (
        True,
        "the only copy",
        ["first"],
        [".git", ".scitex", "README.md", "results.csv"],
    )


def test_the_old_history_is_kept_and_can_be_read(paper, tmp_path):
    """It may hold commits that are nowhere else."""
    # Arrange
    _borrowed(paper.folder, tmp_path)
    # Act
    paper.checker.sync_repository("paper")
    # Assert
    (old,) = (paper.folder / ".git").glob("before-*/git")
    status = _git("-C", paper.folder, "status", "--short").split("\n")
    assert (_git("--git-dir", old, "log", "-1", "--format=%s"), status) == (
        "mine\n",
        ["?? .scitex/", "?? results.csv", ""],
    )


def test_a_failed_sync_leaves_such_a_history_in_its_place(paper, tmp_path):
    # Arrange
    _borrowed(paper.folder, tmp_path)
    paper.server.rename(paper.server.with_name("gone"))
    # Act
    done, _message = paper.checker.sync_repository("paper")
    # Assert
    last = _git("-C", paper.folder, "log", "-1", "--format=%s")
    assert (done, last) == (False, "mine\n")


@NOT_OPENED
def test_such_a_history_is_not_called_healthy(paper, tmp_path, kind):
    # Arrange
    kind(paper.folder, tmp_path)
    paper.checker.client.list_repositories = lambda name: [{"name": "paper", "id": 1}]
    # Act
    issues, _stats = paper.checker.check_all_repositories()
    # Assert
    assert [issue.issue_type for issue in issues] == ["history_not_opened"]


def test_sync_leaves_a_history_that_works(paper, tmp_path):
    # Arrange
    _git("clone", "-q", tmp_path / "work", tmp_path / "mine")
    _git("-C", tmp_path / "mine", "commit", "--allow-empty", "-qm", "mine")
    (tmp_path / "mine/.git").rename(paper.folder / ".git")
    # Act
    done, _message = paper.checker.sync_repository("paper")
    # Assert
    last = _git("-C", paper.folder, "log", "-1", "--format=%s")
    assert (done, last) == (True, "mine\n")


# EOF
