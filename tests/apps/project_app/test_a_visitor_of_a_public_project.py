"""A visitor reads a public project: nothing empty, closed or leading nowhere."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from django.utils import translation

from apps.infra.project_app.services.last_changes import last_changes

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_files_in_and_out import Place  # noqa: E402


@pytest.fixture
def public(db):
    place = Place("public")
    yield place
    place.end()


def _git(root, *arguments):
    who = ["-c", "user.name=Ann", "-c", "user.email=ann@example.org"]
    subprocess.run(
        ["git", *who, "-c", "core.hooksPath=/dev/null", *arguments],
        cwd=root,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def history(public):
    """Two commits, and a file that is in none."""
    (public.root / "表.txt").write_text("1")
    _git(public.root, "init", "-q")
    _git(public.root, "add", "README.md", "表.txt")
    _git(public.root, "commit", "-q", "-m", "Say what this is | first")
    _git(public.root, "add", "data")
    _git(public.root, "commit", "-q", "-m", "Add the table")
    (public.root / "new.txt").write_text("new")
    return public


def _page(place, who="visitor", folder=""):
    client = place.person(who)
    address = f"/{place.owner.username}/p/{folder}?view=repository"
    return client.get(address).content.decode()


def _messages(root, names, folder=""):
    found = last_changes(root, names, folder)
    return {name: change["message"] for name, change in found.items()}


def test_every_entry_has_its_own_last_change(history):
    # Arrange
    names = ["README.md", "data", "表.txt", "new.txt"]
    # Act
    messages = _messages(history.root, names)
    # Assert
    assert messages == {
        "README.md": "Say what this is | first",
        "data": "Add the table",
        "表.txt": "Say what this is | first",
    }


def test_a_file_in_a_folder_is_not_taken_for_one_above(history):
    # Arrange
    (history.root / "sample.csv").write_text("not committed")
    # Act
    messages = [
        _messages(history.root, ["sample.csv"]),
        _messages(history.root, ["sample.csv"], "data"),
    ]
    # Assert
    assert messages == [{}, {"sample.csv": "Add the table"}]


def test_the_date_is_in_the_readers_language(history):
    # Arrange
    names = ["data"]
    # Act
    with translation.override("ja"):
        when = last_changes(history.root, names)["data"]["time_ago"]
    # Assert
    assert when.endswith("前")


@pytest.mark.parametrize("folder", ["", "data/"])
def test_a_page_with_history_names_the_last_change(history, folder):
    # Arrange
    column = "Last commit date"
    # Act
    page = _page(history, folder=folder)
    # Assert
    assert (column in page, "Add the table" in page) == (True, True)


def test_a_file_in_no_commit_is_said_to_be_so(history):
    # Arrange
    words = "Not committed yet"
    # Act
    page = _page(history)
    # Assert
    assert page.count(words) == 1


@pytest.mark.parametrize("folder", ["", "data/"])
def test_a_project_without_history_has_no_empty_columns(public, folder):
    # Arrange
    words = ("Last commit", "Not committed yet")
    # Act
    page = _page(public, folder=folder)
    # Assert
    assert [word in page for word in words] == [False, False]


@pytest.mark.parametrize(
    "who, offered",
    [("visitor", [False, False]), ("member", [True, False]), ("owner", [True, True])],
)
def test_a_tab_is_offered_to_those_who_can_open_it(public, who, offered):
    # Arrange
    start = f'href="/{public.owner.username}/p'
    # Act
    page = _page(public, who, "data/")
    # Assert
    assert [f'{start}/{tab}/"' in page for tab in ("review", "settings")] == offered


@pytest.mark.parametrize("who, offered", [("member", False), ("owner", True)])
def test_the_settings_of_a_project_are_offered_to_those_who_manage_it(
    public, who, offered
):
    # Arrange
    tab = 'data-hub-tab="settings"'
    # Act
    page = _page(public, who)
    # Assert
    assert (tab in page) is offered


@pytest.mark.parametrize(
    "who, shown",
    [("visitor", False), ("stranger", False), ("member", True), ("owner", True)],
)
def test_the_grades_for_an_ai_are_shown_to_those_who_work_there(public, who, shown):
    # Arrange
    client = public.person(who)
    # Act
    tree = client.get(f"/{public.owner.username}/p/api/file-tree/").json()["tree"]
    # Assert
    assert {"grade" in item for item in tree} == {shown}


def test_the_tree_written_into_the_page_names_no_grades_to_a_visitor(public):
    # Arrange
    client = public.person("visitor")
    # Act
    page = client.get(f"/{public.owner.username}/p/").content.decode()
    # Assert
    assert ("scitex-tree-" in page, '\\"grade\\"' in page) == (True, False)


@pytest.mark.parametrize(
    "contents, words",
    [
        ([{"type": "file", "name": "a.csv", "path": "a.csv"}], "コミットメッセージなし"),
        ([], "空のフォルダ"),
    ],
)
def test_the_file_list_speaks_the_readers_language(contents, words):
    # Arrange
    from django.template.loader import render_to_string
    from django.utils import translation

    part = "project_app/repository/file_directory_partials/file_directory_file_list.html"
    # Act
    with translation.override("ja"):
        text = render_to_string(part, {"contents": contents})
    # Assert
    assert words in text
