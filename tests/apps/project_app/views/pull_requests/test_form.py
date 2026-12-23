"""The commits of a pull request are read from a real git repository."""

import subprocess
from datetime import datetime, timezone

import pytest
from django.contrib.auth.models import User

from apps.infra.project_app.models import Project, PullRequest
from apps.infra.project_app.views.pull_requests.form import sync_pr_commits

pytestmark = pytest.mark.django_db

WHEN = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def _git(root, *args):
    stamp = WHEN.isoformat()
    subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        env={
            "PATH": "/usr/bin:/bin",
            "HOME": str(root),
            "GIT_AUTHOR_NAME": "Ada",
            "GIT_AUTHOR_EMAIL": "ada@example.org",
            "GIT_AUTHOR_DATE": stamp,
            "GIT_COMMITTER_NAME": "Ada",
            "GIT_COMMITTER_EMAIL": "ada@example.org",
            "GIT_COMMITTER_DATE": stamp,
        },
    )


@pytest.fixture
def pull_request(settings, tmp_path):
    """A pull request whose source branch is one commit ahead."""
    settings.BASE_DIR = tmp_path
    owner = User.objects.create_user("form-owner", "o@example.org", "x")
    project = Project.objects.create(name="paper", slug="paper", owner=owner)
    root = tmp_path / "data/users/form-owner/proj/paper"
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "commit", "-q", "--allow-empty", "-m", "Start")
    _git(root, "switch", "-q", "-c", "draft")
    _git(root, "commit", "-q", "--allow-empty", "-m", "Add the method")
    return PullRequest.objects.create(
        project=project,
        title="Method",
        author=owner,
        source_branch="draft",
        target_branch="main",
    )


def test_the_new_commit_is_recorded_with_its_author_and_time(pull_request):
    # Arrange
    recorded = pull_request.commits.values_list(
        "commit_message", "author_name", "author_email", "committed_at"
    )
    # Act
    sync_pr_commits(pull_request)
    # Assert
    assert list(recorded.all()) == [("Add the method", "Ada", "ada@example.org", WHEN)]
