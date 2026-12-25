"""Every function of the Hub that talks to the Git server sends the credential.

A project's ``origin`` holds no credential on purpose: its ``.git/config`` is mounted
into the user's console, and a token there could be read by others. So each transfer
has to bring its own. One that forgot it had none at all, and Git asked for a name
nobody could type: on 2026-09-06 production had logged "Could not push to Gitea" 1044
times in 19 hours, once for every visitor workspace that was reset, while everything
else on the Git server worked.

``services.project_git`` gives it to every transfer now, and
``tests/develop/test_one_door_to_git.py`` refuses a call that goes past it. Here the
functions run for real, against a server that writes down what it was sent.

Card: hub-visitor-workspace-gitea-push-fails-46-of-46-20260828
"""

from __future__ import annotations

import pytest

from tests.apps.project_app.services.project_git.conftest import (  # noqa: F401
    BASIC,
    git,
    give_programs,
    listener,
    make_project,
    marks,
    project,
)

pytestmark = [pytest.mark.django_db, pytest.mark.security]


def _wrapper(*args):
    def call(paper):
        from apps.infra.project_app.views.repository.api.git_utils import (
            run_git_command,
        )

        return run_git_command(paper.folder, list(args))

    call.__name__ = args[0]
    return call


def _commit_and_push(paper):
    from apps.infra.project_app.services.git_service import git_commit_and_push

    (paper.folder / "a.txt").write_text("changed\n")
    git(paper.folder, "config", "user.name", "Ada")
    git(paper.folder, "config", "user.email", "ada@example.org")
    return git_commit_and_push(paper.folder, "changed", branch="main")


def _pull(paper):
    from apps.infra.project_app.services.git_service import git_pull

    return git_pull(paper.folder, branch="main")


def _copy(paper):
    from apps.infra.project_app.services.project_copy import _run

    return _run._git(["push", "-q", "origin", "+refs/heads/*:refs/heads/*"], paper.folder)


@pytest.mark.parametrize(
    "transfer",
    [
        _wrapper("push", "origin", "HEAD"),
        _wrapper("pull", "--ff-only"),
        _wrapper("fetch"),
        _commit_and_push,
        _pull,
        _copy,
    ],
    ids=lambda f: f.__name__.strip("_"),
)
def test_a_transfer_brings_the_credential(project, listener, transfer):  # noqa: F811
    # Arrange
    git(project.folder, "remote", "add", "origin", f"{listener.url}/ada/paper.git")
    # Act
    try:
        transfer(project)
    except RuntimeError:
        pass  # the server answers 404 to everything
    # Assert
    assert {login for _path, login in listener.seen} == {BASIC}


# EOF
