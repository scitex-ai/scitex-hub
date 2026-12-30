"""Moving an entry between folders loses nothing, overwrites nothing, follows no link."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

from apps.infra.project_app.services.safe_move import move, open_folder


@pytest.fixture
def here(tmp_path):
    (tmp_path / "from").mkdir()
    (tmp_path / "to").mkdir()
    return tmp_path


@pytest.fixture
def elsewhere(here):
    """A folder on another file system than ``here``."""
    memory = Path("/dev/shm")
    if not memory.is_dir() or memory.stat().st_dev == here.stat().st_dev:
        pytest.skip("this machine has no second file system to write to")
    with tempfile.TemporaryDirectory(dir=memory) as folder:
        yield Path(folder)


def _move(source: Path, name: str, target: Path, new_name: str = "") -> None:
    with open_folder(source) as old, open_folder(target) as new:
        move(old, name, new, new_name)


def _work(folder: Path) -> None:
    """A folder ``run`` with a file, a program, a folder and links."""
    run = folder / "run"
    (run / "deep").mkdir(parents=True)
    (run / "deep" / "a.txt").write_text("text")
    (run / "tool").write_text("#!/bin/sh\n")
    (run / "tool").chmod(0o750)
    (run / "outside").symlink_to("/etc/hostname")
    (run / "broken").symlink_to("nowhere")


def _seen(run: Path) -> dict:
    """Every entry below *run*: a link's target, a file's content and mode."""
    return {
        str(p.relative_to(run)): os.readlink(p)
        if p.is_symlink()
        else ("folder" if p.is_dir() else (p.read_text(), p.stat().st_mode & 0o777))
        for p in sorted(run.rglob("*"))
    }


def test_a_folder_moves_with_its_links_as_links(here):
    # Arrange
    _work(here / "from")
    before = _seen(here / "from" / "run")
    # Act
    _move(here / "from", "run", here / "to")
    # Assert
    assert (_seen(here / "to" / "run"), os.listdir(here / "from")) == (before, [])


def test_a_folder_moves_whole_to_another_file_system(here, elsewhere):
    # Arrange
    _work(here / "from")
    before = _seen(here / "from" / "run")
    # Act
    _move(here / "from", "run", elsewhere)
    # Assert
    assert (_seen(elsewhere / "run"), os.listdir(here / "from")) == (before, [])


def test_a_copy_that_fails_half_way_leaves_the_original_and_no_remains(here, elsewhere):
    # Arrange: a pipe cannot be copied; it comes after the files before it.
    _work(here / "from")
    os.mkfifo(here / "from" / "run" / "zz-pipe")
    names = sorted(os.listdir(here / "from" / "run"))
    # Act
    try:
        _move(here / "from", "run", elsewhere)
        failed = False
    except OSError:
        failed = True
    # Assert
    left = sorted(os.listdir(here / "from" / "run"))
    assert (failed, left, os.listdir(elsewhere)) == (True, names, [])


@pytest.mark.parametrize("fails", [False, True])
def test_a_read_only_folder_inside_leaves_no_remains_at_either_end(
    here, elsewhere, fails
):
    # Arrange
    _work(here / "from")
    if fails:  # after the read-only folder was copied
        os.mkfifo(here / "from" / "run" / "deep" / "pipe")
    (here / "from" / "run" / "deep").chmod(0o500)
    # Act
    try:
        _move(here / "from", "run", elsewhere)
    except OSError:
        pass
    # Assert
    seen = os.listdir(here / "from"), os.listdir(elsewhere)
    assert seen == ((["run"], []) if fails else ([], ["run"]))


@pytest.mark.parametrize("kind", ["file", "folder"])
def test_what_is_already_there_is_never_overwritten(here, kind):
    # Arrange
    _work(here / "from")
    there = here / "to" / "run"
    there.mkdir() if kind == "folder" else there.write_text("newer")
    # Act
    # Assert
    with pytest.raises(FileExistsError):
        _move(here / "from", "run", here / "to")


def test_what_is_already_there_is_not_overwritten_across_file_systems(here, elsewhere):
    # Arrange
    (here / "from" / "a.txt").write_text("older")
    (elsewhere / "a.txt").write_text("newer")
    # Act
    try:
        _move(here / "from", "a.txt", elsewhere)
    except FileExistsError:
        pass
    # Assert
    assert (
        (here / "from" / "a.txt").read_text(),
        (elsewhere / "a.txt").read_text(),
        os.listdir(elsewhere),
    ) == ("older", "newer", ["a.txt"])


def test_a_folder_reached_through_a_link_is_not_opened(here):
    # Arrange
    (here / "to" / "inner").mkdir()
    (here / "from" / "link").symlink_to(here / "to")
    # Act
    # Assert
    with pytest.raises(OSError):
        with open_folder(here / "from", ["link", "inner"]):
            pass
