"""Restore brings the repository that was asked for, or says no and makes nothing.

The Git server is a folder of real bare repositories behind the client's own HTTP
interface, so "restored" is judged by the files and commits that arrive.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
from django.contrib.auth.models import User
from django.test import Client

from apps.infra.gitea_app.api_client import GiteaClient
from apps.infra.gitea_app.models import GitAccount
from apps.infra.project_app.models import Project
from apps.infra.project_app.services import repository_health_service as service

pytestmark = pytest.mark.django_db


def _git(*args) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.org"]
    done = subprocess.run(
        ["git", *who, *map(str, args)], check=True, capture_output=True, text=True
    )
    return done.stdout


class Server:
    """Answers the few questions of the client about Ada's repositories."""

    def __init__(self, root: Path):
        self.root = root
        self.ids: dict[str, int] = {}
        self.away = False
        self.asked: list[tuple[str, str]] = []

    def add(self, name: str, text: str) -> None:
        work = self.root.parent / f"work-{name}"
        _git("init", "-q", "-b", "main", work)
        (work / "data.csv").write_text(text)
        _git("-C", work, "add", "-A")
        _git("-C", work, "commit", "-qm", f"history of {name}")
        _git("clone", "-q", "--bare", work, self.root / f"ada/{name}.git")
        self.ids[name] = len(self.ids) + 1

    def _described(self, name: str) -> dict:
        return {"id": self.ids[name], "name": name, "html_url": f"http://x/ada/{name}"}

    def __call__(self, method, url, headers=None, json=None, **_):
        self.asked.append((method, url))
        if self.away:
            raise requests.ConnectionError("no route")
        if url.endswith("/users/ada"):
            return self._answer(200, {"id": 1, "login": "ada", "is_admin": False})
        if url.endswith("/users/ada/repos"):
            return self._answer(200, [self._described(n) for n in self.ids])
        name = url.rpartition("/")[2]
        if method == "POST":
            raise AssertionError("no repository is to be created")
        if name not in self.ids:
            return self._answer(404, {"message": "not found"})
        if method == "PATCH":
            new = json["name"]
            folder = self.root / "ada"
            (folder / f"{name}.git").rename(folder / f"{new}.git")
            self.ids[new] = self.ids.pop(name)
            name = new
        if method == "DELETE":
            del self.ids[name]
            return self._answer(204, {})
        return self._answer(200, self._described(name))

    @staticmethod
    def _answer(code, body):
        response = requests.Response()
        response.status_code = code
        response._content = json.dumps(body).encode()
        return response


@pytest.fixture
def ada(settings, tmp_path):
    settings.BASE_DIR = tmp_path / "hub"
    settings.GITEA_URL = str(tmp_path / "server")
    server = Server(tmp_path / "server")
    server.add("old-study", "the only copy")
    user = User.objects.create_user("ada", "ada@example.org")
    GitAccount.objects.create(user=user, account_id=1)
    client = GiteaClient(base_url="http://x", token="t", transport=server)
    return SimpleNamespace(
        user=user,
        server=server,
        checker=service.RepositoryHealthChecker(user, client=client),
        home=tmp_path / "hub/data/users/ada/proj",
    )


def _restored(ada, name):
    folder = ada.home / name
    commits = _git("-C", folder, "log", "--format=%s").strip()
    return (folder / "data.csv").read_text(), commits


@pytest.mark.parametrize("name", ["old-study", "New-Name"])
def test_the_repository_that_was_asked_for_arrives(ada, name):
    # Arrange
    slug = name.lower()
    # Act
    done, _message, project = ada.checker.restore_orphaned_repository("old-study", name)
    # Assert
    assert (done, project.slug, _restored(ada, slug)) == (
        True,
        slug,
        ("the only copy", "history of old-study"),
    )


@pytest.mark.parametrize("name", ["old-study", "New-Name"])
def test_afterwards_no_repository_is_left_to_delete(ada, name):
    # Arrange
    ada.checker.restore_orphaned_repository("old-study", name)
    # Act
    issues, _stats = ada.checker.check_all_repositories()
    # Assert
    assert [issue.issue_type for issue in issues] == ["healthy"]


def test_nothing_is_added_to_what_the_person_had(ada):
    # Arrange
    ada.checker.restore_orphaned_repository("old-study", "old-study")
    # Act
    files = _git("-C", ada.home / "old-study", "ls-files").split()
    # Assert
    assert files == ["data.csv"]


def _name_of_a_project(ada):
    ada.server.add("taken", "of a project")
    Project.objects.bulk_create([Project(name="taken", slug="taken", owner=ada.user)])
    return "taken"


def _name_of_another_repository(ada):
    ada.server.add("other", "also unused")
    return "other"


def _name_that_is_none(ada):
    return "?!"


@pytest.mark.parametrize(
    "chosen",
    [_name_of_a_project, _name_of_another_repository, _name_that_is_none],
    ids=lambda f: f.__name__.strip("_"),
)
def test_a_name_that_cannot_be_used_changes_nothing(ada, chosen):
    # Arrange
    name = chosen(ada)
    before = dict(ada.server.ids), Project.objects.count()
    # Act
    done, message, project = ada.checker.restore_orphaned_repository("old-study", name)
    # Assert
    after = dict(ada.server.ids), Project.objects.count()
    assert (done, bool(message), project, after) == (False, True, None, before)


def test_a_repository_that_is_not_there(ada):
    # Arrange
    # Act
    done, message, _project = ada.checker.restore_orphaned_repository("nowhere", "x")
    # Assert
    assert (done, "no repository" in message, Project.objects.count()) == (
        False,
        True,
        0,
    )


def _server_away(ada):
    ada.server.away = True


def _clone_fails(ada):
    folder = ada.server.root / "ada/old-study.git/HEAD"
    folder.write_text("damaged")


def _folder_with_another_history(ada):
    _git("init", "-q", ada.home / "new-name")


@pytest.mark.parametrize(
    "trouble",
    [_server_away, _clone_fails, _folder_with_another_history],
    ids=lambda f: f.__name__.strip("_"),
)
def test_a_restore_that_fails_leaves_everything_as_it_was(ada, trouble):
    # Arrange
    trouble(ada)
    folders = sorted(p.name for p in ada.home.glob("*"))
    # Act
    done, message, _project = ada.checker.restore_orphaned_repository(
        "old-study", "New-Name"
    )
    # Assert
    after = sorted(p.name for p in ada.home.glob("*"))
    left = list(ada.server.ids), Project.objects.count(), after
    assert (done, "nothing was changed" in message, left) == (
        False,
        True,
        (["old-study"], 0, folders),
    )


def test_sync_says_when_the_server_is_away(ada):
    # Arrange
    Project.objects.bulk_create([Project(name="p", slug="p", owner=ada.user)])
    ada.server.away = True
    # Act
    answer = ada.checker.sync_repository("p")
    # Assert
    assert answer == (
        False,
        "The Git server cannot be reached now; nothing was changed.",
    )


def test_a_repository_of_a_project_is_not_deleted(ada):
    # Arrange: its repository has another name than the project.
    row = Project(name="p", slug="p", gitea_repo_name="old-study", owner=ada.user)
    Project.objects.bulk_create([row])
    # Act
    done, _message = ada.checker.delete_orphaned_repository("old-study")
    # Assert
    assert (done, list(ada.server.ids)) == (False, ["old-study"])


def test_a_repository_of_a_project_is_not_called_unused(ada):
    # Arrange
    row = Project(name="p", slug="p", gitea_repo_name="old-study", owner=ada.user)
    Project.objects.bulk_create([row])
    # Act
    issues, _stats = ada.checker.check_all_repositories()
    # Assert
    assert "orphaned_in_gitea" not in [issue.issue_type for issue in issues]


def test_without_an_answer_nothing_is_called_missing(ada, settings):
    # Arrange
    settings.GITEA_URL = "http://127.0.0.1:1"
    settings.GITEA_TOKEN = "t"
    client = Client()
    client.force_login(ada.user)
    # Act
    answer = client.get("/ada/api/repository-health/")
    # Assert
    assert (answer.status_code, answer.json()["error"]) == (
        503,
        "The Git server cannot be reached now; nothing was changed.",
    )


# EOF
