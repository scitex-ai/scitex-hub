"""The paper's version from the project repository's tags (Live Paper ``paper-version/1``).

Real git repositories in ``tmp_path``; no mocks. Like ``git describe --tags``:
the latest reachable tag and the changes since; tags as written, newest
first by tag date; nothing tagged, no tag; not a repository, no record.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from apps.workspace.live_paper_app.paper_version import read_paper_version


def _git(root: Path, *args: str, date: str = "2026-12-01T10:00:00+00:00") -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_DATE": date,
        "GIT_COMMITTER_DATE": date,
        "GIT_AUTHOR_NAME": "a",
        "GIT_AUTHOR_EMAIL": "a@example.org",
        "GIT_COMMITTER_NAME": "a",
        "GIT_COMMITTER_EMAIL": "a@example.org",
    }
    subprocess.run(
        ["git", "-C", str(root), *args], check=True, env=env, capture_output=True
    )


def _repo(tmp_path: Path, commits: int) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    _git(root, "init", "-q")
    for i in range(commits):
        _git(
            root,
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            f"c{i}",
            date=f"2026-12-0{i + 1}T10:00:00+00:00",
        )
    return root


def test_an_untagged_repository_has_no_tag_and_counts_its_changes(tmp_path):
    # Arrange
    root = _repo(tmp_path, 3)
    # Act
    record = read_paper_version(root)
    # Assert
    assert (record["tag"], record["changes"]) == (None, 3)


def test_on_a_tag_there_are_no_changes(tmp_path):
    # Arrange
    root = _repo(tmp_path, 2)
    _git(root, "tag", "v1.2.0")
    # Act
    record = read_paper_version(root)
    # Assert
    assert (record["tag"], record["changes"]) == ("v1.2.0", 0)


def test_after_a_tag_the_changes_are_counted(tmp_path):
    # Arrange
    root = _repo(tmp_path, 1)
    _git(root, "tag", "v1.2.3-alpha")
    _git(
        root,
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "more",
        date="2026-12-05T10:00:00+00:00",
    )
    _git(
        root,
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "more",
        date="2026-12-06T10:00:00+00:00",
    )
    # Act
    record = read_paper_version(root)
    # Assert
    assert (record["tag"], record["changes"]) == ("v1.2.3-alpha", 2)


def test_tags_are_listed_as_written_newest_first_by_tag_date(tmp_path):
    # Arrange: names that semver would order differently.
    root = _repo(tmp_path, 3)
    _git(
        root,
        "tag",
        "-a",
        "v1.2.9a",
        "-m",
        "a",
        "HEAD~2",
        date="2026-12-01T10:00:00+00:00",
    )
    _git(
        root,
        "tag",
        "-a",
        "v1.2.10",
        "-m",
        "b",
        "HEAD~1",
        date="2026-12-02T10:00:00+00:00",
    )
    _git(
        root,
        "tag",
        "-a",
        "submitted",
        "-m",
        "c",
        "HEAD",
        date="2026-12-03T10:00:00+00:00",
    )
    # Act
    record = read_paper_version(root)
    # Assert
    assert [t["name"] for t in record["tags"]] == ["submitted", "v1.2.10", "v1.2.9a"]


def test_a_directory_without_a_repository_has_no_record(tmp_path):
    # Arrange
    root = tmp_path / "plain"
    root.mkdir()
    # Act
    record = read_paper_version(root)
    # Assert
    assert record is None
