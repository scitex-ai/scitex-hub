"""What "Start over" took: brought back, out of reach meanwhile, deleted in the end.

Over HTTP with real users, files, Git and an installed app (``start_over_hub``).
"""

# ruff: noqa: F811 - pytest fixtures are named twice
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("scitex_sdk.made", reason="this SciTeX SDK has no `made` yet")

from apps.infra.project_app.services import project_work, start_over  # noqa: E402
from apps.infra.project_app.services.start_over import _kept  # noqa: E402
from apps.infra.project_app.services.start_over._made import Thing  # noqa: E402
from tests.apps.hub_api.start_over_hub import (  # noqa: E402, F401
    ARTICLE,
    HANDLE,
    KEPT,
    client,
    files,
    hub,
    owner,
    post,
    project,
    restore,
    root,
    start,
)
from tests.apps.hub_api.test_project_reset import write  # noqa: E402

pytestmark = pytest.mark.django_db(transaction=True)


# -- bring back --------------------------------------------------------------


def test_bringing_back_restores_every_file(client, root):
    # Arrange
    (root / "report" / "link").symlink_to("/etc/hostname")
    before = files(root)
    start(client)
    # Act
    answer = restore(client)
    # Assert
    assert (
        answer.json()["data"]["beside"],
        files(root),
        client.get(KEPT, {"project": HANDLE}).json()["data"],
    ) == ([], before, [])


def test_a_run_that_was_cut_off_is_listed_and_can_be_brought_back(
    client, root, owner, project
):
    # Arrange: the record is written, one of two things has moved, then the end.
    before = files(root)
    things = [Thing("report", "Report"), Thing(".scitex/maker/articles", "Articles")]
    with project_work.alone(project.pk):
        run, _record = _kept.new_run(project, owner, things)
    (root / "report").rename(run / "files" / "report")
    write(run / "files", ".moving-" + "0" * 32 + "/half.txt", "a copy cut off")
    # Act
    answer = restore(client)
    # Assert
    assert (answer.status_code, files(root)) == (200, before)


def test_a_file_made_since_is_kept_and_the_older_one_put_beside_it(client, root):
    # Arrange
    start(client)
    write(root, ARTICLE, "made again\n")
    # Act
    back = restore(client).json()["data"]
    # Assert
    beside = ".scitex/maker/articles/1/article.restored.md"
    assert (
        back["beside"],
        (root / ARTICLE).read_text(),
        (root / beside).read_text(),
    ) == ([{"path": ARTICLE, "put_at": beside}], "made again\n", "corrected by hand\n")


@pytest.mark.parametrize("run", ["..", "20260101t000000z-00000000", "lock"])
def test_an_id_that_is_not_kept_is_not_found(client, root, run):
    # Arrange
    start(client)
    # Act
    answer = post(client, f"{KEPT}/{run}/restore")
    # Assert
    assert answer.status_code in (400, 404)


# -- where it is kept --------------------------------------------------------


def test_what_is_kept_lies_in_a_closed_folder_outside_the_users_own(
    client, root, hub, project
):
    # Arrange: the project as it is
    # Act
    start(client)
    # Assert
    kept = project_work.folder_of(project.pk)
    assert (
        kept.is_relative_to(hub / "so-owner"),
        [p.stat().st_mode & 0o777 for p in (kept.parent, kept)],
    ) == (False, [0o700, 0o700])


@pytest.mark.parametrize("how", ["file", "listing", "link", "download", "own files"])
def test_no_file_route_reaches_what_is_kept(client, root, project, how):
    # Arrange
    start(client)
    run = next(project_work.folder_of(project.pk).glob("*z-*"))
    inside = os.path.relpath(run / "files" / ARTICLE, root)
    (root / "way").symlink_to(run / "files")
    urls = {
        "file": f"/api/v1/hub/files/{inside.replace('/', '~')}?project={HANDLE}",
        "listing": f"/api/v1/hub/files?project={HANDLE}&prefix=../../../.start-over",
        "link": f"/api/v1/hub/files/way~{ARTICLE.replace('/', '~')}?project={HANDLE}",
        "download": f"/{HANDLE}/archive/",
        "own files": "/apps/files/api/list/?path=../.start-over",
    }
    # Act
    answer = client.get(urls[how])
    # Assert
    body = b"".join(answer) if answer.streaming else answer.content
    assert b"corrected by hand" not in body and b"article.md" not in body


# -- deleted for good --------------------------------------------------------


@pytest.mark.parametrize(("days", "left"), [(29, 1), (30, 0)])
def test_after_thirty_days_it_is_deleted(client, root, project, days, left):
    # Arrange
    start(client)
    # Act
    start_over.delete_expired(datetime.now(timezone.utc) + timedelta(days=days))
    # Assert
    assert len(start_over.kept_runs(project)) == left


def test_with_the_project_what_was_kept_goes_too(client, root, project):
    # Arrange
    start(client)
    kept = project_work.folder_of(project.pk)
    there = kept.exists()
    # Act
    project.delete()
    # Assert
    assert (there, kept.exists()) == (True, False)


def test_with_the_account_what_was_kept_goes_too(client, root, project, owner):
    # Arrange
    from apps.infra.accounts_app.services.account_deletion import _service

    start(client)
    kept = project_work.folder_of(project.pk)
    snapshot = _service._snapshot(owner)
    # Act
    outcome = _service._forget_start_overs(snapshot["project_ids"])
    # Assert
    assert (outcome[0], kept.exists()) == ("ok", False)


def test_what_belongs_to_no_project_is_deleted_by_the_daily_task(client, root, project):
    # Arrange: the deletion of the row was not followed by that of the folder.
    from apps.infra.project_app.tasks import delete_expired_start_overs

    start(client)
    kept = project_work.folder_of(project.pk)
    lost = kept.with_name("999999999")
    kept.rename(lost)
    # Act
    done = delete_expired_start_overs()
    # Assert
    assert (done["orphaned"], lost.exists()) == (1, False)


def test_the_hubs_own_folder_is_not_taken_for_a_deleted_users(client, root):
    # Arrange
    from apps.infra.accounts_app.services.account_deletion import find_orphans

    start(client)
    # Act
    orphans = find_orphans(gitea_client_factory=None)
    # Assert
    assert project_work.FOLDER not in orphans["user_dirs"]
