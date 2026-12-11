#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The project-name rule in the client package (no Django, no server).

A project name is a repository name (``owner/name``, GitHub rules). The CLI
and the Python API refuse a bad name before any server call; the server
imports the same function.
"""

from __future__ import annotations

import pytest
from click.testing import CliRunner

from scitex_hub.project import (
    project_create,
    project_rename,
    suggest_project_name,
    validate_project_name,
)

PAPER_TITLE = "Record Forward, Verify Backward (latest)"


@pytest.mark.parametrize(
    "name",
    ["clew-paper", "user.github.io", "my_project_1.0", "_private", "A" * 100, "x"],
)
def test_github_style_names_are_accepted(name):
    # Arrange
    expected = (True, None)
    # Act
    result = validate_project_name(name)
    # Assert
    assert result == expected


@pytest.mark.parametrize(
    "name, fragment",
    [
        ("Record Forward, Verify Backward", "no spaces or commas"),
        ("two words", "no spaces or commas"),
        ("a,b", "no spaces or commas"),
        ("a/b", "no spaces or commas"),
        ("../../users/victim", "no spaces or commas"),
        ("café", "no spaces or commas"),
        ("", "cannot be empty"),
        ("   ", "cannot be empty"),
        (None, "cannot be empty"),
        ("A" * 101, "100 characters"),
        (".", "start with a period"),
        ("..", "start with a period"),
        (".ssh", "start with a period"),
        ("-rf", "start with a period or a hyphen"),
        ("repo.git", "cannot end with"),
        ("Repo.GIT", "cannot end with"),
        ("notes.wiki", "cannot end with"),
        ("api", "reserved"),
        ("Settings", "reserved"),
    ],
)
def test_other_names_are_refused_with_a_reason(name, fragment):
    # Arrange
    candidate = name
    # Act
    valid, error = validate_project_name(candidate)
    # Assert
    assert (valid, fragment in error) == (False, True)


def test_free_text_becomes_a_valid_suggestion():
    # Arrange
    text = PAPER_TITLE
    # Act
    suggestion = suggest_project_name(text)
    # Assert
    assert suggestion == "record-forward-verify-backward-latest"


def test_accented_text_is_folded_to_ascii():
    # Arrange
    text = "Café Study"
    # Act
    suggestion = suggest_project_name(text)
    # Assert
    assert suggestion == "cafe-study"


def test_text_with_no_usable_characters_falls_back():
    # Arrange
    text = "!!!"
    # Act
    suggestion = suggest_project_name(text, fallback="clew-paper")
    # Assert
    assert suggestion == "clew-paper"


class _NeverCalled:
    def __init__(self):
        self.calls = 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        return {"success": True}


def test_python_api_refuses_a_bad_name_before_the_server_call():
    # Arrange
    transport = _NeverCalled()
    # Act
    # Assert
    with pytest.raises(ValueError, match="no spaces or commas"):
        project_create(PAPER_TITLE, request_fn=transport)


def test_python_api_rename_refuses_a_bad_name():
    # Arrange
    new_name = "My Paper, final"
    # Act
    # Assert
    with pytest.raises(ValueError, match="no spaces or commas"):
        project_rename("my-paper", new_name)


def test_cli_create_refuses_a_bad_name_even_in_a_dry_run():
    # Arrange
    from scitex_hub._cli.project import project

    runner = CliRunner()
    # Act
    result = runner.invoke(project, ["create", PAPER_TITLE, "--dry-run"])
    # Assert
    assert result.exit_code == 2
