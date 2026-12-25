"""A repository is made or brought in beside the project and put there at once."""

from __future__ import annotations

import contextlib
import os
import threading
import time

import pytest

from apps.infra.project_app.services.project_git import bring

from .conftest import git


def _tree(folder):
    return sorted(
        str(p.relative_to(folder))
        for p in folder.rglob("*")
        if p.is_file() and ".git/" not in f"{p.relative_to(folder)}"
    )


def test_a_new_repository_has_no_hooks_and_works(tmp_path):
    # Arrange
    folder = tmp_path / "paper"
    folder.mkdir()
    (folder / "a.txt").write_text("one\n")
    # Act
    bring.create(folder, branch="main")
    # Assert
    status = git(folder, "status", "--porcelain", "--branch").stdout.splitlines()
    assert (status, (folder / ".git/hooks").exists(), os.listdir(tmp_path)) == (
        ["## No commits yet on main", "?? a.txt"],
        False,
        ["paper"],
    )


@pytest.mark.parametrize("kind", ["folder", "link"])
def test_what_is_there_already_stays(tmp_path, kind):
    # Arrange
    folder, other = tmp_path / "paper", tmp_path / "other"
    folder.mkdir()
    other.mkdir()
    if kind == "link":
        (folder / ".git").symlink_to(other)
    else:
        (folder / ".git").mkdir()
    # Act
    bring.create(folder)
    # Assert
    assert (os.listdir(other), os.listdir(folder)) == ([], [".git"])


def test_the_content_is_exchanged_and_the_folder_stays(make_project, tmp_path):
    # Arrange
    folder, new = make_project(), make_project("new", tmp_path / "prepared")
    (folder / "old.txt").write_text("old")
    (new / "sub").mkdir()
    (new / "sub/b.txt").write_text("b")
    before = folder.stat().st_ino
    # Act
    bring.put_in_place(new, folder)
    # Assert
    assert (_tree(folder), folder.stat().st_ino == before, os.listdir(new)) == (
        [".gitattributes", "a.txt", "sub/b.txt"],
        True,
        [],
    )


def test_a_reader_never_finds_half_a_history(make_project, tmp_path):
    """While it is exchanged, the history is the old one, none, or the new one."""
    # Arrange
    folder = make_project()
    good = {git(folder, "rev-parse", "HEAD").stdout, ""}
    prepared = []
    for number in range(6):
        new = make_project(f"new{number}", tmp_path / "prepared")
        git(new, "commit", "--allow-empty", "-qm", f"number {number}")
        good.add(git(new, "rev-parse", "HEAD").stdout)
        prepared.append(new)
    from apps.infra.project_app.services import project_git

    seen, stop = set(), threading.Event()

    def read():
        while not stop.is_set():
            head = ["git", "rev-parse", "HEAD"]
            done = project_git.run(head, cwd=folder, capture_output=True, text=True)
            seen.add(done.stdout if done.returncode == 0 else "")

    reader = threading.Thread(target=read)
    reader.start()
    # Act
    for new in prepared:
        bring.put_in_place(new, folder)
    stop.set()
    reader.join()
    # Assert
    assert seen <= good


def test_a_failure_leaves_the_project_as_it_was(make_project, tmp_path):
    # Arrange
    folder = make_project()
    before = _tree(folder), git(folder, "rev-parse", "HEAD").stdout
    missing = tmp_path / "missing"
    # Act
    with contextlib.suppress(OSError):
        bring.put_in_place(missing, folder)
    # Assert
    after = _tree(folder), git(folder, "rev-parse", "HEAD").stdout
    assert (after, os.listdir(tmp_path)) == (before, ["paper"])


class _Then:
    """A path that does something at the moment when it is read."""

    def __init__(self, act):
        self.act = act

    def __fspath__(self):
        return self.act()


def test_a_killed_process_leaves_the_persons_files(make_project, tmp_path):
    """Killed while they wait beside the project, they are there and stay there."""
    # Arrange
    folder = make_project()
    child = os.fork()
    if child == 0:
        try:
            bring.put_in_place(_Then(lambda: os._exit(9)), folder)
        finally:
            os._exit(1)
    # Act
    ended = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
    (waiting,) = tmp_path.glob(".hub-*")
    os.utime(waiting, (0, 0))
    with bring.beside(folder):  # this one removes what is left of old clones
        pass
    # Assert
    assert (ended, (waiting / "a.txt").read_text(), (waiting / ".git").is_dir()) == (
        9,
        "one\n",
        True,
    )


def test_a_file_that_cannot_be_moved_back_is_not_deleted(make_project, tmp_path):
    # Arrange
    folder = make_project()

    def fail():
        (folder / "a.txt").mkdir()
        (folder / "a.txt/in the way").touch()
        raise OSError("the disk is gone")

    # Act
    with contextlib.suppress(OSError):
        bring.put_in_place(_Then(fail), folder)
    # Assert
    (waiting,) = tmp_path.glob(".hub-*")
    assert ((waiting / "a.txt").read_text(), (folder / ".git").is_dir()) == (
        "one\n",
        True,
    )


def test_what_is_left_of_an_old_clone_is_removed(tmp_path):
    # Arrange
    ages = {".hub-clone-old": 2, ".hub-clone-young": 0.5, ".hub-kept-old": 2}
    ages |= {".hub-new-old": 2, "paper": 2}
    for name, days in ages.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "file").touch()
        when = time.time() - days * 24 * 60 * 60
        os.utime(tmp_path / name, (when, when))
    # Act
    with bring.beside(tmp_path / "paper"):
        pass
    # Assert
    assert sorted(os.listdir(tmp_path)) == sorted(ages.keys() - {".hub-clone-old"})


def test_a_history_is_taken_over_without_starting_anything(
    make_project, tmp_path, give_programs, marks
):
    # Arrange
    source = make_project()
    git(source, "tag", "v1")
    git(source, "branch", "other")
    give_programs(source)
    marks.seen()
    target = tmp_path / "copy"
    target.mkdir()
    bring.create(target)
    # Act
    why = bring.bring_history(source, target)
    # Assert
    names = git(target, "for-each-ref", "--format=%(refname)").stdout.split()
    assert (why, names, marks.seen()) == (
        None,
        ["refs/heads/main", "refs/heads/other", "refs/tags/v1"],
        [],
    )


def test_a_repository_without_commits_has_no_history(tmp_path):
    # Arrange
    for name in ("source", "target"):
        (tmp_path / name).mkdir()
        bring.create(tmp_path / name)
    # Act
    why = bring.bring_history(tmp_path / "source", tmp_path / "target")
    # Assert
    assert why is None


# EOF
