"""Placing files where the disk or the project says no: real files and rights."""

import os

import pytest

from apps.infra.project_app.services.placing_files import (
    KEEP_BOTH,
    REPLACE,
    InvalidPlace,
    NotAllowed,
    _Batch,
    place,
)


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "lab"
    folder.mkdir()
    (folder / "S01.pdf").write_bytes(b"first batch")
    return folder


def _files(root):
    return {
        path.relative_to(root).as_posix(): (
            "dir" if path.is_dir() else path.read_bytes()
        )
        for path in root.rglob("*")
    }


def _refused(call, error):
    with pytest.raises(error) as caught:
        call()
    return caught.value


# -- version control metadata --------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        ".git",
        ".git/hooks/post-commit",
        "sub/dir/.git/config",
        ".GIT/config",
        "git~1/config",
        "GIT~1",
        ".git./config",
        ".git /config",
        ".git. . /config",
        ".git::$INDEX_ALLOCATION/config",
        ".g‌it/config",
        "sub\\.git\\config",
        ".hg/hgrc",
        "in-git/hooks/post-commit",
    ],
)
def test_nothing_is_placed_in_version_control_metadata(root, path):
    # Arrange
    (root / ".git" / "hooks").mkdir(parents=True)
    (root / "in-git").symlink_to(".git")
    before = _files(root)
    # Act
    _refused(lambda: place(root, [(path, [b"x"])], REPLACE), InvalidPlace)
    # Assert
    assert _files(root) == before


@pytest.mark.parametrize(
    "path",
    [
        ".gitignore",
        ".gitattributes",
        ".github/workflows/ci.yml",
        "git/notes.txt",
        "a.git",
        "my.git/x",
        "git~notes.txt",
        "~1",
    ],
)
def test_names_that_only_look_like_it_are_allowed(root, path):
    # Arrange
    batch = [(path, [b"x"])]
    # Act
    placed = place(root, batch)
    # Assert
    assert (placed[0].path, (root / path).read_bytes()) == (path, b"x")


# -- the disk says no ----------------------------------------------------------


def test_what_cannot_be_linked_is_moved_aside_and_comes_back(root):
    # Arrange: the kernel refuses a link to a folder with the same EPERM as one
    # to another uid's file, which a single uid cannot make
    (root / "theirs").mkdir()
    batch = _Batch(root)
    folder = batch._open(root)
    # Act
    batch._keep(folder, "theirs", "old-0")
    aside = (root / "theirs").exists(), (root / batch.stage / "old-0").exists()
    os.replace("old-0", "theirs", src_dir_fd=batch.stage_fd, dst_dir_fd=folder)
    batch.close()
    # Assert
    assert (aside, _files(root)) == (
        (False, True),
        {"S01.pdf": b"first batch", "theirs": "dir"},
    )


@pytest.fixture
def read_only(root):
    """A folder with a file, where nothing can be changed."""
    folder = root / "scans"
    folder.mkdir()
    (folder / "S01.pdf").write_bytes(b"theirs")
    folder.chmod(0o555)
    yield folder
    folder.chmod(0o755)


@pytest.mark.usefixtures("read_only")
@pytest.mark.parametrize("choice", [REPLACE, KEEP_BOTH])
def test_a_folder_that_refuses_is_a_clear_answer(root, choice):
    # Arrange
    batch = [("first.txt", [b"x"]), ("scans/S01.pdf", [b"second"])]
    # Act
    refused = _refused(lambda: place(root, batch, choice), NotAllowed)
    # Assert
    assert (refused.names, refused.as_json().status_code, _files(root)) == (
        ["scans/S01.pdf"],
        403,
        {"S01.pdf": b"first batch", "scans": "dir", "scans/S01.pdf": b"theirs"},
    )


def test_a_project_folder_that_refuses_is_a_clear_answer(root):
    # Arrange
    root.chmod(0o555)
    # Act
    refused = _refused(lambda: place(root, [("a.txt", [b"x"])]), NotAllowed)
    # Assert
    assert refused.names == ["a.txt"]
