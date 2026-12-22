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
    assert service.repo.head.commit.hexsha == sha


def test_nothing_to_save_makes_no_version(service):
    # Arrange
    service.commit("first")
    # Act
    sha = service.commit("again")
    # Assert
    assert sha is None
