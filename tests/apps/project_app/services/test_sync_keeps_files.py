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
