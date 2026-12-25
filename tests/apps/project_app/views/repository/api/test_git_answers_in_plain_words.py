"""When git refuses, the page shows a sentence that helps, and nothing internal.

Real repositories: the project, a bare one in the part of the Git server, and a
second clone in the part of a colleague.
"""

import json
import os
import subprocess

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.utils import translation

from apps.infra.gitea_app.models import GitAccount
from apps.infra.project_app.models import Project
from apps.infra.project_app.services.git_service import git_commit_and_push
from apps.infra.project_app.services.git_words import git_words

pytestmark = [pytest.mark.django_db, pytest.mark.security]

API = "/plain/lab/api/git"
WHO = ("-c", "user.name=Colleague", "-c", "user.email=c@example.org")
#: Hooks that a developer's machine puts into every new repository stay out.
NO_HOOKS = ("-q", "--template=")
PULL_FIRST = "The Git server has newer commits. Pull first, then push again."
NO_PERMISSION_HERE = (
    "SciTeX Hub has no permission to change a file or folder of this project. "
    "Change its permissions, then try again."
)


def _git(folder, *args, **more):
    return subprocess.run(
        ["git", *WHO, *args], cwd=folder, capture_output=True, text=True, **more
    )


class Lab:
    """The project, its Git server, and a colleague's copy."""

    def __init__(self, tmp_path):
        owner = User.objects.create_user("plain", "plain@example.org", password="x")
        GitAccount.objects.create(user=owner, account_id=1)
        project = Project.objects.create(name="lab", slug="lab", owner=owner)
        self.root = project.get_local_path()
        self.root.mkdir(parents=True, exist_ok=True)
        self.server = tmp_path / "server/plain/lab.git"
        self.server.parent.mkdir(parents=True)
        self.other = tmp_path / "other"
        _git(tmp_path, "init", *NO_HOOKS, "--bare", "-b", "main", str(self.server))
        _git(self.root, "init", *NO_HOOKS, "-b", "main")
        (self.root / "a.txt").write_text("one\n")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "first")
        _git(self.root, "remote", "add", "origin", f"file://{self.server}")
        _git(self.root, "push", "-q", "-u", "origin", "main")
        _git(tmp_path, "clone", *NO_HOOKS, str(self.server), str(self.other))
        self.client = Client()
        self.client.force_login(owner)

    def colleague_pushes(self, text):
        (self.other / "a.txt").write_text(text)
        _git(self.other, "commit", "-q", "-am", "theirs")
        _git(self.other, "push", "-q", "origin", "main")

    def commit(self, text):
        (self.root / "a.txt").write_text(text)
        _git(self.root, "commit", "-q", "-am", "mine")

    def post(self, action, **body):
        return self.client.post(
            f"{API}/{action}/", json.dumps(body), content_type="application/json"
        )

    def error(self, action, **body):
        return self.post(action, **body).json()["error"]


@pytest.fixture
def lab(tmp_path):
    with override_settings(BASE_DIR=tmp_path, GITEA_URL=f"file://{tmp_path}/server"):
        yield Lab(tmp_path)


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en", PULL_FIRST),
        (
            "ja",
            "Git サーバーに新しいコミットがあります。先にプルしてから、"
            "もう一度プッシュしてください。",
        ),
    ],
)
def test_a_push_behind_the_server_says_to_pull_first(lab, language, expected):
    # Arrange
    lab.colleague_pushes("theirs\n")
    lab.commit("mine\n")
    lab.client.cookies["django_language"] = language
    # Act
    error = lab.error("push")
    # Assert
    assert error == expected


def test_a_pull_with_new_commits_on_both_sides_says_how_to_join_them(lab):
    # Arrange
    lab.colleague_pushes("theirs\n")
    lab.commit("mine\n")
    # Act
    error = lab.error("pull")
    # Assert
    assert "git pull --no-rebase" in error


def test_a_commit_in_the_middle_of_a_conflict_says_what_to_do(lab):
    # Arrange
    lab.colleague_pushes("theirs\n")
    lab.commit("mine\n")
    _git(lab.root, "pull", "-q", "--no-rebase")
    # Act
    error = lab.error("commit", message="joined")
    # Assert
    assert error.startswith("The same place was changed on both sides")


def test_changes_that_a_pull_would_overwrite_are_named_as_the_reason(lab):
    # Arrange
    lab.colleague_pushes("theirs\n")
    (lab.root / "a.txt").write_text("not committed\n")
    # Act
    error = lab.error("pull")
    # Assert
    assert error.startswith("You have changes here that would be lost.")


def test_a_server_that_does_not_answer_is_not_named_with_its_address(lab):
    # Arrange
    _git(lab.root, "remote", "set-url", "origin", "http://127.0.0.1:1/plain/lab.git")
    # Act
    with override_settings(GITEA_URL="http://127.0.0.1:1"):
        error = lab.error("push")
    # Assert
    assert error == (
        "The Git server cannot be reached now. Please try again in a few minutes."
    )


def test_a_failed_push_after_a_commit_is_told_in_the_same_words(lab):
    # Arrange
    lab.colleague_pushes("theirs\n")
    (lab.root / "b.txt").write_text("b\n")
    _git(lab.root, "add", "-A")
    # Act
    answer = lab.post("commit", message="mine", push=True).json()
    # Assert
    assert (answer["success"], answer["push_error"]) == (True, PULL_FIRST)


def test_a_push_stopped_for_a_key_says_so(lab):
    # Arrange
    hook = lab.server / "hooks" / "pre-receive"
    hook.parent.mkdir()
    hook.write_text(
        "#!/bin/sh\n"
        "echo 'This push was stopped: it brings a key into a public project.' >&2\n"
        "exit 1\n"
    )
    hook.chmod(0o755)
    lab.commit("mine\n")
    # Act
    error = lab.error("push")
    # Assert
    assert error.startswith("Not sent: the commits bring a key into a public project")


def test_a_repository_that_cannot_be_written_is_a_matter_of_permissions(lab):
    # Arrange
    (lab.root / "b.txt").write_text("b\n")
    (lab.root / ".git").chmod(0o555)
    # Act
    answer = lab.post("stage", paths=["b.txt"]).json()
    (lab.root / ".git").chmod(0o755)
    # Assert
    assert (answer["error"], answer["errors"]) == (
        f"b.txt: {NO_PERMISSION_HERE}",
        [{"path": "b.txt", "error": NO_PERMISSION_HERE}],
    )


def test_a_new_file_in_a_locked_folder_cannot_be_discarded(lab):
    # Arrange
    locked = lab.root / "locked"
    locked.mkdir()
    (locked / "new.txt").write_text("new")
    locked.chmod(0o555)
    # Act
    error = lab.error("discard", paths=["locked/new.txt"])
    locked.chmod(0o755)
    # Assert
    assert error == f"locked/new.txt: {NO_PERMISSION_HERE}"


def test_an_ignored_file_is_not_staged_and_the_reason_is_given(lab):
    # Arrange
    (lab.root / ".gitignore").write_text("*.log\n")
    (lab.root / "x.log").write_text("x")
    # Act
    error = lab.error("stage", paths=["x.log"])
    # Assert
    assert "ignore list (.gitignore)" in error


def test_a_branch_that_does_not_exist(lab):
    # Arrange
    url = f"{API}/diff/?from=nosuch"
    # Act
    error = lab.client.get(url).json()["error"]
    # Assert
    assert error == "This branch or commit does not exist in this project."


def test_a_project_without_a_commit_has_no_history(lab):
    # Arrange
    _git(lab.root, "checkout", "-q", "--orphan", "empty")
    # Act
    error = lab.client.get(f"{API}/history/").json()["error"]
    # Assert
    assert error == "There is no commit in this project yet."


def test_a_project_without_a_server(lab):
    # Arrange
    _git(lab.root, "remote", "remove", "origin")
    # Act
    error = lab.error("push")
    # Assert
    assert error == "This project is not connected to a repository on the Git server."


def test_an_unknown_project_is_a_404_with_words(lab):
    # Arrange
    url = "/plain/nosuch/api/git/history/"
    # Act
    answer = lab.client.get(url)
    # Assert
    assert (answer.status_code, answer.json()["error"]) == (
        404,
        "This project was not found.",
    )


def test_what_git_wrote_is_in_the_log(lab, caplog):
    # Arrange
    _git(lab.root, "remote", "set-url", "origin", "http://me:pass@127.0.0.1:1/x.git")
    # Act
    with override_settings(GITEA_URL="http://127.0.0.1:1"):
        lab.post("push")
    # Assert
    assert ("http://127.0.0.1:1/plain/lab.git" in caplog.text, "pass@" in caplog.text) == (
        True,
        False,
    )


def test_a_commit_without_a_name_says_where_to_enter_it(tmp_path):
    # Arrange
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "LC_ALL": "C.UTF-8"}
    run = {"cwd": tmp_path, "env": env, "capture_output": True, "text": True}
    subprocess.run(["git", "init", "-q"], **run)
    subprocess.run(["git", "config", "user.useConfigOnly", "true"], **run)
    # Act
    done = subprocess.run(["git", "commit", "--allow-empty", "-m", "x"], **run)
    # Assert
    assert git_words(done.stderr).startswith("Git does not know who makes this commit")


def test_the_service_answers_in_the_same_words(lab):
    # Arrange
    lab.colleague_pushes("theirs\n")
    (lab.root / "b.txt").write_text("b\n")
    for key, value in (("user.name", "Plain"), ("user.email", "plain@example.org")):
        subprocess.run(["git", "-C", lab.root, "config", key, value], check=True)
    # Act
    with translation.override("en"):
        done = git_commit_and_push(lab.root, "mine", branch="main")
    # Assert
    assert done == (False, f"{PULL_FIRST} Your commit is saved in the project.")
