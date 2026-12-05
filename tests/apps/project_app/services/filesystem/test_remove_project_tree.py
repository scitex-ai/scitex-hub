#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""remove_project_tree removes base/slug and refuses everything else.

Real temporary directories; no mocks.
"""

import os
import tempfile
from pathlib import Path

import pytest

from apps.infra.project_app.services.filesystem.operations import (
    remove_project_tree,
)


@pytest.fixture
def layout():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        base = root / "users" / "alice" / "proj"
        (base / "paper" / "data").mkdir(parents=True)
        (base / "paper" / "data" / "x.csv").write_text("1\n")
        outside = root / "users" / "bob" / "proj" / "secret"
        outside.mkdir(parents=True)
        (outside / "keep.txt").write_text("bob\n")
        yield base, outside


def test_remove_project_tree_removes_the_named_project_directory(layout):
    # Arrange
    base, _ = layout
    # Act
    remove_project_tree(base, "paper")
    # Assert
    assert not (base / "paper").exists()


def test_remove_project_tree_returns_none_when_nothing_is_there(layout):
    # Arrange
    base, _ = layout
    # Act
    result = remove_project_tree(base, "absent")
    # Assert
    assert result is None


@pytest.mark.parametrize("slug", ["..", ".", "", "a/b", "../bob", "a\\b", "a\x00b"])
def test_remove_project_tree_refuses_a_slug_that_is_not_one_segment(layout, slug):
    # Arrange
    base, _ = layout
    # Act
    # Assert
    with pytest.raises(ValueError):
        remove_project_tree(base, slug)


def test_remove_project_tree_refusal_leaves_the_owner_root_intact(layout):
    # Arrange
    base, _ = layout
    # Act
    try:
        remove_project_tree(base, "..")
    except ValueError:
        pass
    # Assert
    assert (base / "paper" / "data" / "x.csv").is_file()


def test_symlinked_project_entry_is_unlinked_not_followed(layout):
    # Arrange
    base, outside = layout
    os.symlink(outside, base / "evil")
    # Act
    remove_project_tree(base, "evil")
    # Assert
    assert (outside / "keep.txt").is_file()


def test_symlinked_project_entry_itself_is_removed(layout):
    # Arrange
    base, outside = layout
    os.symlink(outside, base / "evil")
    # Act
    remove_project_tree(base, "evil")
    # Assert
    assert not (base / "evil").is_symlink()


def test_symlink_inside_the_project_is_not_followed(layout):
    # Arrange
    base, outside = layout
    os.symlink(outside, base / "paper" / "link-out")
    # Act
    remove_project_tree(base, "paper")
    # Assert
    assert (outside / "keep.txt").is_file()


def test_regular_file_at_the_project_path_is_refused(layout):
    # Arrange
    base, _ = layout
    (base / "notadir").write_text("x")
    # Act
    # Assert
    with pytest.raises(ValueError):
        remove_project_tree(base, "notadir")


if __name__ == "__main__":
    pytest.main([os.path.abspath(__file__), "-v"])
