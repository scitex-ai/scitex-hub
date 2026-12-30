"""What starts with a dot is for the members of a public project, in every place."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_files_in_and_out import Place, _names  # noqa: E402

SECRET = "a referee wrote this"
RECORD = ".scitex/live-paper/referee-notes/README.md"
NESTED = "data/.notes/記録.txt"


def _git(root, *arguments):
    who = ["-c", "user.name=Ann", "-c", "user.email=ann@example.org"]
    run = subprocess.run(
        ["git", *who, "-c", "core.hooksPath=/dev/null", *arguments],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    return run.stdout.strip()


@pytest.fixture
def place(db):
    """A public project; its second commit adds a hidden file at two depths."""
    place = Place("public")
    _git(place.root, "init", "-q", "-b", "main")
    _git(place.root, "add", ".")
    _git(place.root, "commit", "-q", "-m", "one")
    for name in (RECORD, NESTED):
        (place.root / name).parent.mkdir(parents=True)
        (place.root / name).write_text(f"{SECRET}\n")
    (place.root / "seen.txt").write_text("everybody reads this\n")
    _git(place.root, "add", "-A", "-f")
    _git(place.root, "commit", "-q", "-m", "two")
    yield place
    place.end()


def _get(place, who, path):
    return place.person(who).get(f"/{place.owner.username}/p/{path}")


#: Pages and answers that list or compare files, and a word a visitor finds there.
PLACES = [
    ("api/file-tree/", "seen.txt"),
    ("", "seen.txt"),
    ("?view=repository", "seen.txt"),
    ("data/", "sample.csv"),
    ("api/git/diff/?from=HEAD~1&to=HEAD", "everybody reads this"),
    ("commit/HEAD/", "everybody reads this"),
]


@pytest.mark.parametrize("path, seen", PLACES)
@pytest.mark.parametrize("who", ["visitor", "stranger"])
def test_who_is_no_member_meets_no_hidden_name_or_text(place, who, path, seen):
    # Arrange
    hidden = (SECRET, "referee-notes", ".notes")
    # Act
    text = _get(place, who, path).content.decode()
    # Assert
    assert (seen in text, [word for word in hidden if word in text]) == (True, [])


@pytest.mark.parametrize("who", ["member", "guest", "owner"])
@pytest.mark.parametrize(
    "path, word",
    [
        ("api/file-tree/", "referee-notes"),
        ("data/?view=repository", ".notes"),
        ("api/git/diff/?from=HEAD~1&to=HEAD", SECRET),
        ("commit/HEAD/", SECRET),
        (f"commits/main/{RECORD}", "two"),
    ],
)
def test_a_member_sees_everything_as_before(place, who, path, word):
    # Arrange
    client_page = path
    # Act
    text = _get(place, who, client_page).content.decode()
    # Assert
    assert word in text


@pytest.mark.parametrize(
    "path",
    [
        ".scitex/",
        ".scitex/live-paper/referee-notes/",
        "data/.notes/",
        f"blob/{RECORD}",
        f"tree/main/{RECORD}",
        "tree/main/.scitex/no-such-name",
        "tree/main/data/.notes/",
        f"commits/main/{RECORD}",
        f"api/git/history/?path={RECORD}",
    ],
)
def test_the_address_of_a_hidden_place_is_not_found_by_a_visitor(place, path):
    # Arrange
    who = "visitor"
    # Act
    answer = _get(place, who, path)
    # Assert
    assert answer.status_code == 404


def test_a_comparison_of_one_hidden_file_is_empty_for_a_visitor(place):
    # Arrange
    address = f"api/git/diff/?from=HEAD~1&to=HEAD&path={RECORD}"
    # Act
    answer = _get(place, "visitor", address).json()
    # Assert
    assert (answer.get("diff", ""), answer.get("stat", "")) == ("", "")


def test_a_changed_hidden_file_is_not_in_the_visitors_status(place):
    # Arrange
    (place.root / RECORD).write_text("changed")
    (place.root / "seen.txt").write_text("changed")
    # Act
    files = _get(place, "visitor", "api/git/status/").json()["files"]
    # Assert
    assert [item["path"] for item in files] == ["seen.txt"]


@pytest.mark.parametrize(
    "who, hidden", [("visitor", 0), ("stranger", 0), ("member", 2), ("owner", 2)]
)
def test_the_zip_holds_the_hidden_files_for_members_only(place, who, hidden):
    # Arrange
    (place.root / "data/.scitex").mkdir()
    (place.root / "data/.scitex/a.txt").write_text(SECRET)
    # Act
    names = _names(place.zip(place.person(who)))
    # Assert
    assert ("seen.txt" in names, sum("/." in f"/{name}" for name in names)) == (
        True,
        hidden,
    )


@pytest.mark.parametrize("who, told", [("visitor", True), ("owner", False)])
def test_a_visitor_is_told_that_there_are_files_for_members(place, who, told):
    # Arrange
    mark = "data-members-only"
    # Act
    page = _get(place, who, "").content.decode()
    # Assert
    assert (mark in page) is told


def test_without_hidden_files_nothing_is_said(db):
    # Arrange
    place = Place("public")
    # Act
    try:
        page = _get(place, "visitor", "").content.decode()
    finally:
        place.end()
    # Assert
    assert "data-members-only" not in page
