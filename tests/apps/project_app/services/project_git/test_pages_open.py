"""A project without a repository the Hub opens is a normal project with files.

Many projects have no ``.git`` at all. Their pages, and those of a project whose
``.git`` leads elsewhere, open and list the files.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings

from apps.infra.project_app.models import Project

from .conftest import git

pytestmark = pytest.mark.django_db

PAGES = (
    "",
    "tree/main/",
    "blob/a.txt",
    "issues/",
    "pulls/",
    "commits/main/",
    "api/file-tree/",
    "api/git/status/",
    "api/git/history/",
    "api/git/diff/",
)


def _nothing(folder, other):
    """No ``.git``."""


def _link(folder, other):
    (folder / ".git").symlink_to(other / ".git")


def _pointer(folder, other):
    (folder / ".git").write_text(f"gitdir: {other}/.git\n")


def _borrowed_objects(folder, other):
    shutil.copytree(other / ".git", folder / ".git")
    (folder / ".git/objects/info/alternates").write_text(f"{other}/.git/objects\n")


def _broken_settings(folder, other):
    shutil.copytree(other / ".git", folder / ".git")
    (folder / ".git/config").write_text("[core\nnonsense")


@pytest.fixture
def ada(tmp_path):
    with override_settings(USER_DATA_ROOT=str(tmp_path / "users")):
        user = User.objects.create_user("ada", "ada@example.org")
        client = Client(raise_request_exception=False)
        client.force_login(user)
        folder = tmp_path / "users/ada/proj/paper"
        folder.mkdir(parents=True)
        (folder / "a.txt").write_text("in the project\n")
        row = Project(name="paper", slug="paper", owner=user)
        Project.objects.bulk_create([row])
        yield client, folder


@pytest.mark.parametrize(
    "kind",
    [_nothing, _link, _pointer, _borrowed_objects, _broken_settings],
    ids=lambda f: f.__name__.strip("_"),
)
@pytest.mark.parametrize("where", PAGES, ids=lambda p: p or "project")
def test_the_page_opens_and_tells_nothing_of_the_other(
    ada, make_project, tmp_path, kind, where
):
    # Arrange
    client, folder = ada
    other = make_project("secret", tmp_path / "somebody")
    (other / ".git/logs/HEAD").write_text("")
    kind(folder, other)
    # Act
    answer = client.get(f"/ada/paper/{where}", follow=True)
    # Assert
    told = answer.content.decode("utf-8", "replace")
    assert (answer.status_code < 500, "somebody" in told) == (True, False)


@pytest.mark.parametrize("kind", [_nothing, _link], ids=["nothing", "link"])
def test_the_files_are_listed(ada, make_project, tmp_path, kind):
    # Arrange
    client, folder = ada
    kind(folder, make_project("secret", tmp_path / "somebody"))
    # Act
    answer = client.get("/ada/paper/api/file-tree/")
    # Assert
    assert (answer.status_code, "a.txt" in answer.content.decode()) == (200, True)


def _no_repository(folder, other):
    """Only files."""


def _refused(folder, other):
    (folder / ".git").symlink_to(other / ".git")


@pytest.mark.parametrize("kind", [_no_repository, _refused], ids=["none", "refused"])
def test_discarding_deletes_nothing_without_a_repository(
    ada, make_project, tmp_path, kind
):
    """A failed Git once meant "a new file", and the file was deleted."""
    # Arrange
    client, folder = ada
    kind(folder, make_project("secret", tmp_path / "somebody"))
    # Act
    answer = client.post(
        "/ada/paper/api/git/discard/",
        {"paths": ["a.txt"]},
        content_type="application/json",
    ).json()
    # Assert
    assert (answer["success"], (folder / "a.txt").exists()) == (False, True)


def test_discarding_a_new_file_removes_it(ada, make_project, tmp_path):
    # Arrange
    client, folder = ada
    shutil.copytree(make_project("mine", tmp_path / "b") / ".git", folder / ".git")
    (folder / "new.txt").write_text("new")
    # Act
    client.post(
        "/ada/paper/api/git/discard/",
        {"paths": ["new.txt"]},
        content_type="application/json",
    )
    # Assert
    assert not (folder / "new.txt").exists()


@pytest.mark.parametrize(
    ("message", "sentence"),
    [("", "Write a commit message first."), ("words", "No changes are staged.")],
)
def test_a_commit_that_cannot_be_made_says_why(
    ada, make_project, tmp_path, message, sentence
):
    # Arrange
    client, folder = ada
    shutil.copytree(make_project("mine", tmp_path / "b") / ".git", folder / ".git")
    # Act
    answer = client.post(
        "/ada/paper/api/git/commit/",
        {"message": message},
        content_type="application/json",
    )
    # Assert
    assert (answer.status_code, sentence in answer.json()["error"]) == (400, True)


def test_the_status_names_every_file_as_it_is_called(ada, make_project, tmp_path):
    """Also a Japanese name, one with a space, and one that is no UTF-8."""
    # Arrange
    client, folder = ada
    shutil.copytree(make_project("mine", tmp_path / "b") / ".git", folder / ".git")
    (folder / ".gitattributes").write_text("*.txt filter=anyname diff=mine merge=drv\n")
    names = ["\u7d50\u679c 1.csv", "old.csv"]
    for name in names:
        (folder / name).write_text("1\n2\n3\n4\n")
    (folder / "a.txt").write_text("one\n")
    git(folder, "add", "-A")
    git(folder, "commit", "-qm", "more")
    (folder / names[0]).write_text("1\n2\n3\nchanged\nnew\n")
    git(folder, "mv", "old.csv", "new.csv")
    (folder / "sub").mkdir()
    Path(os.fsdecode(bytes(folder) + b"/caf\xe9.txt")).write_text("x")
    # Act
    answer = client.get("/ada/paper/api/git/status/").json()
    # Assert
    found = {f["path"]: (f["status"], f["changes"]) for f in answer["files"]}
    assert found == {
        "\u7d50\u679c 1.csv": ("modified", 3),
        "old.csv -> new.csv": ("renamed", 0),
        "caf\ufffd.txt": ("untracked", 0),
    }


# EOF
