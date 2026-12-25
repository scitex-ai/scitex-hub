"""Starting over where the Hub, which is not root, may not change a folder of the project.

Real rights on real folders: a folder of mode 0500 cannot be moved, emptied or
filled by its own owner either, which is what a folder of another account is to
the Hub. The person reads which folder it is, and nothing has changed.
"""

# ruff: noqa: F811 - pytest fixtures are named twice
from __future__ import annotations

import os

import pytest

pytest.importorskip("scitex_sdk.made", reason="this SciTeX SDK has no `made` yet")

from apps.infra.project_app.services import start_over  # noqa: E402
from tests.apps.hub_api.start_over_hub import (  # noqa: E402, F401
    client,
    files,
    hub,
    owner,
    project,
    restore,
    root,
    start,
)
from tests.apps.hub_api.test_project_reset import git, write  # noqa: E402

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(os.geteuid() == 0, reason="root may change every folder"),
]


@pytest.fixture
def protect(root):
    """Take the right to write away from a folder; given back after the test."""
    protected = []

    def close(folder: str, mode: int = 0o500):
        (root / folder).chmod(mode)
        protected.append(root / folder)

    yield close
    for folder in protected:
        if folder.exists():
            folder.chmod(0o700)


def _state(root, project):
    return (
        files(root),
        git(root, "status", "--porcelain"),
        start_over.kept_runs(project),
    )


@pytest.mark.parametrize(
    "folder",
    [
        "report",  # the thing itself
        ".scitex/maker/runs/r1",  # one of several, after others that could go
        ".scitex/maker",  # the folder that holds the things
    ],
)
def test_nothing_changes_and_the_answer_names_the_folder(
    client, root, project, protect, folder
):
    # Arrange
    before = _state(root, project)
    protect(folder)
    # Act
    answer = start(client)
    # Assert
    said = answer.json()
    assert (
        answer.status_code,
        said["code"],
        f"“{folder}”" in said["detail"],
        _state(root, project),
    ) == (409, "hub.folder_closed", True, before)


def test_a_protected_folder_out_of_which_a_part_would_go_is_named(
    client, root, project, protect
):
    # Arrange: source.json stays, so the rest has to leave the folder one by one.
    write(root, "report/deep/source.json", "{}")
    write(root, "report/deep/page.html", "made")
    before = _state(root, project)
    protect("report/deep")
    # Act
    said = start(client).json()
    # Assert
    assert ("“report/deep”" in said["detail"], _state(root, project)) == (True, before)


def test_left_out_the_protected_folder_stays_and_the_rest_goes(client, root, protect):
    # Arrange
    protect("report")
    # Act
    answer = start(client, paths=[".scitex/maker/articles"])
    # Assert
    assert (
        answer.status_code,
        (root / "report/index.html").exists(),
        (root / ".scitex/maker/articles").exists(),
    ) == (200, True, False)


def test_a_protected_folder_above_that_nothing_has_to_change_is_no_hindrance(
    client, root, protect
):
    # Arrange
    before = files(root)
    protect(".scitex")
    # Act
    answers = [start(client).status_code, restore(client).status_code]
    # Assert
    assert (answers, files(root)) == ([200, 200], before)


def test_a_protected_folder_deep_inside_goes_along_and_is_deleted_in_the_end(
    client, root, project
):
    # Arrange
    from datetime import datetime, timedelta, timezone

    write(root, "report/deep/page.html", "made")
    (root / "report/deep").chmod(0o500)
    start(client)
    # Act
    done = start_over.delete_expired(datetime.now(timezone.utc) + timedelta(days=30))
    # Assert
    assert (done["expired"], done["failed"], start_over.kept_runs(project)) == (
        1,
        0,
        [],
    )


def test_what_cannot_be_brought_back_yet_is_kept_and_can_be_later(
    client, root, project, protect
):
    # Arrange
    before = files(root)
    start(client)
    protect(".scitex/maker")
    # Act
    refused = restore(client).json()["detail"]
    kept = len(start_over.kept_runs(project))
    (root / ".scitex/maker").chmod(0o700)
    restore(client)
    # Assert
    assert (
        "“.scitex/maker”" in refused,
        kept,
        files(root),
        start_over.kept_runs(project),
    ) == (True, 1, before, [])
