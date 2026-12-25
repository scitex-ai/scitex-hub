"""Writer's saved versions: they are recorded, and start nothing of the user's."""

from __future__ import annotations

import pytest

from apps.workspace.writer_app.services.git_service import GitService


@pytest.fixture
def service(tmp_path):
    folder = tmp_path / "writer"
    folder.mkdir()
    (folder / "main.tex").write_text("one\n")
    service = GitService(folder)  # records a first version by itself
    (folder / "main.tex").write_text("two\n")
    return service


@pytest.mark.parametrize("hook", ["pre-commit", "commit-msg", "post-commit"])
def test_saving_a_version_runs_no_hook_of_the_project(service, hook, tmp_path):
    # Arrange
    mark = tmp_path / "MARK"
    script = service.writer_dir / ".git" / "hooks" / hook
    script.parent.mkdir(exist_ok=True)
    script.write_text(f"#!/bin/sh\ntouch '{mark}'\n")
    script.chmod(0o755)
    # Act
    service.commit("first")
    # Assert
    assert not mark.exists()


def test_a_saved_version_appears_in_the_history(service):
    # Arrange
    message = "first"
    # Act
    sha = service.commit(message)
    # Assert
    assert service.get_commit_history()[0]["sha"] == sha


def test_nothing_to_save_makes_no_version(service):
    # Arrange
    service.commit("first")
    # Act
    sha = service.commit("again")
    # Assert
    assert sha is None


def test_the_history_tells_what_a_version_changed(service):
    # Arrange
    service.commit("second | with | signs\n\nand more", author_name="Ada")
    # Act
    newest, first = service.get_commit_history()
    # Assert
    assert (
        newest["message"],
        newest["author_name"],
        newest["stats"],
        newest["parent_shas"],
        first["parent_shas"],
    ) == (
        "second | with | signs\n\nand more",
        "Ada",
        {"files_changed": 1, "insertions": 1, "deletions": 1},
        [first["sha"]],
        [],
    )


@pytest.mark.parametrize("saved", [False, True])
def test_a_difference_has_both_texts(service, saved):
    # Arrange
    sha = service.commit("second") if saved else None
    # Act
    (file,) = service.get_diff(sha)["files"]
    # Assert
    names = ("path", "change_type", "insertions", "deletions")
    texts = ("original_content", "modified_content")
    assert [file[name] for name in (*names, *texts)] == [
        "main.tex",
        "modified",
        1,
        1,
        "one\n",
        "two\n",
    ]


def test_the_first_version_is_all_new(service):
    # Arrange
    first = service.get_commit_history()[-1]["sha"]
    # Act
    files = service.get_diff(first)["files"]
    # Assert
    assert {f["change_type"] for f in files} == {"added"}


def test_the_status_separates_changed_and_new_files(service):
    # Arrange
    (service.writer_dir / "ü new.tex").write_text("x")
    # Act
    status = service.get_status()
    # Assert
    assert (status["clean"], status["files"]) == (
        False,
        {"modified": ["main.tex"], "staged": [], "untracked": ["ü new.tex"]},
    )


def test_a_branch_is_made_and_entered(service):
    # Arrange
    service.commit("second")
    # Act
    done = service.create_branch("other"), service.switch_branch("other")
    # Assert
    current = [b["name"] for b in service.get_branches() if b["is_current"]]
    assert (done, current) == ((True, True), ["other"])


def test_an_option_is_no_branch(service):
    # Arrange
    # Act
    history = service.get_commit_history(branch="--output=out.txt")
    # Assert
    assert (history, (service.writer_dir / "out.txt").exists()) == ([], False)
