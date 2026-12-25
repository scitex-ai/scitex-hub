"""A new empty project has nothing to commit: its first file is in its repository."""

from __future__ import annotations

import subprocess

import pytest
from django.contrib.auth.models import User
from django.contrib.messages.storage.cookie import CookieStorage
from django.test import RequestFactory

from apps.infra.accounts_app.views.mcp_settings_views import project_folders
from apps.infra.gitea_app.models import GitAccount
from apps.infra.project_app.models import Project
from apps.infra.project_app.services.project_filesystem import (
    get_project_filesystem_manager,
)
from apps.infra.project_app.views.projects.create_handlers import (
    handle_empty_creation,
)


def _git(*args) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.org"]
    done = subprocess.run(
        ["git", *who, *map(str, args)], check=True, capture_output=True, text=True
    )
    return done.stdout


@pytest.fixture
def cloned(db, settings, tmp_path):
    """Ada's project as the Hub makes it: a repository on the server and its clone."""
    settings.BASE_DIR = tmp_path / "hub"
    settings.USER_DATA_ROOT = str(tmp_path / "hub/data/users")
    settings.GITEA_URL = f"file://{tmp_path}/server"
    ada = User.objects.create_user("ada", "ada@example.org")
    GitAccount.objects.create(user=ada, account_id=7)
    work, server = tmp_path / "work", tmp_path / "server/ada/look.git"
    _git("init", "-q", "-b", "main", work)
    (work / "README.md").write_text("# look")
    _git("-C", work, "add", "-A")
    _git("-C", work, "commit", "-qm", "Initial commit")
    _git("clone", "-q", "--bare", work, server)
    folder = tmp_path / "hub/data/users/ada/proj/look"
    _git("clone", "-q", f"file://{server}", folder)
    _git("-C", folder, "config", "user.name", "ada")
    _git("-C", folder, "config", "user.email", "ada@example.org")
    row = Project(name="look", slug="look", owner=ada, gitea_repo_name="look")
    Project.objects.bulk_create([row])
    return Project.objects.get(slug="look"), folder, server


def test_the_readme_is_in_the_repository(cloned):
    # Arrange
    project, folder, server = cloned
    request = RequestFactory().post("/new/")
    request.user = project.owner
    request._messages = CookieStorage(request)
    # Act
    handle_empty_creation(
        request, project, get_project_filesystem_manager(project.owner)
    )
    # Assert
    there = _git("-C", server, "show", "main:README.md")
    assert (
        _git("-C", folder, "status", "--porcelain"),
        there == (folder / "README.md").read_text(),
        there != "# look",
    ) == ("", True, True)


def test_the_folders_of_the_hub_are_no_projects(tmp_path):
    """Settings are written into every project, not into what lies beside them."""
    # Arrange
    for name in ("look", ".hub-kept-x", ".hub-clone-x", "dotfiles"):
        (tmp_path / name).mkdir()
    (tmp_path / "file.txt").touch()
    # Act
    names = [folder.name for folder in project_folders(tmp_path)]
    # Assert
    assert names == ["look"]


# EOF
