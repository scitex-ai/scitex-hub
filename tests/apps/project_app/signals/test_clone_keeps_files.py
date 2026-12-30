#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A clone into a project's folder never removes what a person has there.

A project made while Gitea was away has a folder without a ``.git``. Bringing
its repository later adds the history and the files that are missing. The clone
is real, from a bare repository on this disk. One assertion per test
(STX-TQ007).
"""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from apps.infra.project_app.signals.project_initialization import (
    _clone_gitea_repo_to_data_dir,
)

OWNER, SLUG = "keeper", "study"


def _git(*args) -> str:
    return subprocess.run(
        ["git", *map(str, args)], check=True, capture_output=True, text=True
    ).stdout


class _Project:
    """What the helper reads of a project."""

    is_org_owned = False
    is_app = True  # no Writer or Scholar folders here
    slug = SLUG
    name = SLUG

    def __init__(self, owner):
        self.owner = owner

    def save(self, **_):
        """Nothing to keep."""


@pytest.fixture
def place(tmp_path, settings, db):
    """A repository in "Gitea" and the folder it is brought to."""
    from django.contrib.auth.models import User

    from apps.infra.gitea_app.models import GitAccount

    owner = User.objects.create_user(username=OWNER, email="k@example.org")
    GitAccount.objects.create(user=owner, account_id=1)
    work = tmp_path / "work"
    _git("init", "-q", "-b", "main", work)
    (work / "README.md").write_text("from the repository\n")
    (work / "LICENSE").write_text("MIT\n")
    _git("-C", work, "add", "-A")
    _git(
        "-C", work, "-c", "user.name=t", "-c", "user.email=t@example.org",
        "commit", "-q", "-m", "first",
    )  # fmt: skip
    _git("clone", "-q", "--bare", work, tmp_path / "gitea" / OWNER / f"{SLUG}.git")
    settings.BASE_DIR = tmp_path / "django"
    settings.GITEA_URL = str(tmp_path / "gitea")
    folder = tmp_path / "django" / "data" / "users" / OWNER / "proj" / SLUG
    return SimpleNamespace(folder=folder, project=_Project(owner), root=tmp_path)


@pytest.fixture
def with_files(place):
    """The folder holds a person's files and no history."""
    (place.folder / "data").mkdir(parents=True)
    (place.folder / "data" / "raw.csv").write_text("1,2\n")
    (place.folder / "README.md").write_text("mine\n")
    return place


def test_an_empty_place_gets_the_repository(place):
    # Arrange
    folder = place.folder
    # Act
    _clone_gitea_repo_to_data_dir(place.project)
    # Assert
    assert (folder / "README.md").read_text() == "from the repository\n"


@pytest.mark.parametrize(
    "name, text",
    [("data/raw.csv", "1,2\n"), ("README.md", "mine\n"), ("LICENSE", "MIT\n")],
)
def test_the_files_stay_and_the_missing_ones_come(with_files, name, text):
    # Arrange
    folder = with_files.folder
    # Act
    _clone_gitea_repo_to_data_dir(with_files.project)
    # Assert
    assert (folder / name).read_text() == text


def test_the_history_comes_too(with_files):
    # Arrange
    folder = with_files.folder
    # Act
    _clone_gitea_repo_to_data_dir(with_files.project)
    # Assert
    assert _git("-C", folder, "log", "--format=%s").strip() == "first"


def test_the_changes_show_as_changes(with_files):
    # Arrange
    folder = with_files.folder
    # Act
    _clone_gitea_repo_to_data_dir(with_files.project)
    # Assert
    assert _git("-C", folder, "status", "--short").split() == [
        "M",
        "README.md",
        "??",
        ".scitex/",  # the Hub's own record of the project's environment
        "??",
        "data/",
    ]


def test_a_clone_that_fails_leaves_everything(with_files):
    # Arrange
    with_files.project.slug = SLUG
    (with_files.root / "gitea").rename(with_files.root / "gone")
    # Act
    _clone_gitea_repo_to_data_dir(with_files.project)
    # Assert
    assert sorted(p.name for p in with_files.folder.iterdir()) == ["README.md", "data"]


def test_nothing_else_is_left_beside_the_project(with_files):
    # Arrange
    beside = with_files.folder.parent
    # Act
    _clone_gitea_repo_to_data_dir(with_files.project)
    # Assert
    assert [p.name for p in beside.iterdir()] == [SLUG]


# EOF
