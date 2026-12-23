"""The Hub names the commits it has checked itself, for our own Git server only.

What the hook on the Git server does with the name is tested in
``tests/apps/gitea_app/test_push_check.py``.
"""

import subprocess

import pytest
from django.contrib.auth.models import User

from apps.infra.project_app.models import Project
from apps.infra.project_app.services.keys_in_changes import (
    check_commit,
    checked_options,
)

pytestmark = pytest.mark.django_db


def _git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True
    ).stdout


@pytest.fixture
def ours(tmp_path, settings):
    """A staged change in a project whose origin is our own Git server."""
    settings.BASE_DIR = tmp_path
    settings.SCITEX_HUB_PUSH_CHECK_ENABLED = True
    settings.SCITEX_HUB_GITEA_WEBHOOK_SECRET = "the secret of these tests"
    settings.GITEA_URL = "http://gitea.invalid:3000"
    user = User.objects.create_user("co-owner", "owner@example.org", password="x")
    lab = Project.objects.create(name="lab", slug="lab", owner=user)
    root = lab.get_local_path()
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "a@example.org")
    _git(root, "config", "user.name", "a")
    _git(root, "remote", "add", "origin", "http://gitea.invalid:3000/a/lab.git")
    (root / "a.md").write_text("text\n")
    _git(root, "add", "-A")
    return root


def test_the_git_server_is_told_which_commit_was_checked(ours):
    # Arrange
    tree = check_commit(ours)
    _git(ours, "commit", "-q", "-m", "two")
    head = _git(ours, "rev-parse", "HEAD").decode().strip()
    # Act
    options = checked_options(ours, tree)
    # Assert
    assert (options[0], options[1].split(":")[0]) == ("-o", f"scitex-checked={head}")


def test_a_commit_with_more_than_was_checked_is_not_named(ours):
    # Arrange
    tree = check_commit(ours)
    (ours / "b.md").write_text("staged after the check\n")
    _git(ours, "add", "-A")
    _git(ours, "commit", "-q", "-m", "two")
    # Act
    options = checked_options(ours, tree)
    # Assert
    assert options == []


def test_another_git_server_gets_no_option(ours):
    # Arrange
    _git(ours, "remote", "set-url", "origin", "https://git.example.org/a/lab.git")
    tree = check_commit(ours)
    _git(ours, "commit", "-q", "-m", "two")
    # Act
    options = checked_options(ours, tree)
    # Assert
    assert options == []


def test_no_option_while_pushes_are_not_checked(ours, settings):
    # Arrange
    settings.SCITEX_HUB_PUSH_CHECK_ENABLED = False
    tree = check_commit(ours)
    _git(ours, "commit", "-q", "-m", "two")
    # Act
    options = checked_options(ours, tree)
    # Assert
    assert options == []
