"""A transfer goes to the project's own repository, with a credential for it only."""

from __future__ import annotations

import os

import pytest

from apps.infra.project_app.services import project_git
from apps.infra.project_app.services.project_git import _repository

from .conftest import BASIC, git

def _origin(folder, address):
    git(folder, "remote", "add", "origin", address)


@pytest.mark.parametrize("command", [["fetch", "origin"], ["push", "origin", "main"]])
def test_it_asks_for_the_projects_repository(project, listener, command):
    # Arrange: the file names another one on our server.
    _origin(project.folder, f"{listener.url}/grace/secret.git")
    # Act
    project_git.run(["git", *command], cwd=project.folder, capture_output=True)
    # Assert
    paths = {path.split("/info")[0] for path, _ in listener.seen}
    assert (paths, {login for _, login in listener.seen}) == (
        {"/ada/paper.git"},
        {BASIC},
    )


@pytest.mark.parametrize(
    "address",
    ["https://github.com/a/b.git", "git@github.com:a/b.git", "ext::sh -c x", "/etc"],
)
def test_another_server_is_refused_with_a_sentence(project, listener, address):
    # Arrange
    from apps.infra.project_app.services.git_words import git_words

    _origin(project.folder, address)
    # Act
    done = project_git.run(
        ["git", "push", "origin", "main"],
        cwd=project.folder,
        capture_output=True,
        text=True,
    )
    # Assert
    said = str(git_words(done.stderr))
    assert (done.returncode, listener.seen, "own repository" in said) == (128, [], True)


@pytest.mark.parametrize(
    "address",
    ["https://git.example.org/ada/paper.git", "ssh://git@gitea:2222/ada/paper.git"],
)
def test_our_server_by_another_name_is_ours(project, listener, address):
    # Arrange
    _origin(project.folder, address)
    # Act
    project_git.run(["git", "fetch"], cwd=project.folder, capture_output=True)
    # Assert
    assert {path.split("/info")[0] for path, _ in listener.seen} == {"/ada/paper.git"}


def test_an_address_in_the_command_is_refused(project, listener):
    # Arrange
    _origin(project.folder, f"{listener.url}/ada/paper.git")
    # Act
    done = project_git.run(
        ["git", "fetch", f"{listener.url}/grace/secret.git"],
        cwd=project.folder,
        capture_output=True,
    )
    # Assert
    assert (done.returncode, listener.seen) == (128, [])


@pytest.mark.parametrize("command", ["status", "log", "diff"])
def test_only_a_transfer_gets_the_credential(project, command):
    # Arrange
    _origin(project.folder, "https://git.example.org/ada/paper.git")
    # Act
    with project_git._call(["git", command], project.folder, None, None) as ready:
        given = " ".join([*map(str, ready[0]), *ready[1]["env"].values()])
    # Assert
    assert BASIC not in given


def test_the_credential_is_not_on_the_command_line_nor_on_the_disk(project):
    # Arrange
    _origin(project.folder, "https://git.example.org/ada/paper.git")
    # Act
    with project_git._call(["git", "fetch"], project.folder, None, None) as ready:
        argv, environment = ready[0], ready[1]["env"]
        with open(f"{environment['GIT_COMMON_DIR']}/config") as file:
            written = file.read()
    # Assert
    places = (" ".join(argv), written, (project.folder / ".git/config").read_text())
    given = environment["GIT_CONFIG_KEY_0"], environment["GIT_CONFIG_VALUE_0"]
    address = project_git.address_of(project.row)
    assert ([BASIC in place for place in places], given) == (
        [False, False, False],
        (f"http.{address}.extraHeader", f"Authorization: {BASIC}"),
    )


def test_a_program_in_the_settings_does_not_start_for_a_transfer(
    project, listener, give_programs, marks
):
    # Arrange
    _origin(project.folder, f"{listener.url}/ada/paper.git")
    give_programs(project.folder)
    # Act
    project_git.run(["git", "push", "origin", "main"], cwd=project.folder)
    # Assert
    assert (marks.seen(), len(listener.seen) > 0) == ([], True)


def test_a_transfer_without_an_address_is_refused(make_project):
    # Arrange
    folder = make_project()
    # Act
    # Assert
    with pytest.raises(project_git.RepositoryRefused):
        with _repository.prepared(["push", "origin"], folder):
            os.abort()  # not reached


# EOF
