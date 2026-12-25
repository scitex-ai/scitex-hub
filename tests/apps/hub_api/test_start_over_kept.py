"""What "Start over" took: brought back, out of reach meanwhile, deleted in the end.

Over HTTP with real users, files, Git and an installed app (``start_over_hub``).
"""

# ruff: noqa: F811 - pytest fixtures are named twice
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("scitex_sdk.made", reason="this SciTeX SDK has no `made` yet")

from apps.infra.project_app.services import (  # noqa: E402
    grades,
    project_work,
    start_over,
)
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


VERSION = "issues/2027-01/economy/v1"


def _version(root, **texts):
    """A version of an article: a folder whose files belong together."""
    for name, text in texts.items():
        write(root, f"{VERSION}/{name}.json", text)


def _below(root, folder):
    return {
        str(p.relative_to(root / folder)): p.read_text()
        for p in sorted((root / folder).rglob("*"))
        if p.is_file()
    }


def test_an_old_version_is_put_whole_beside_the_new_one_and_never_mixed(client, root):
    # Arrange
    _version(root, facts="old facts", edits="old edits")
    start(client)
    _version(root, facts="new facts")
    # Act
    back = restore(client).json()["data"]
    # Assert
    assert (_below(root, "issues"), back["beside"]) == (
        {
            "2027-01/economy/v1/facts.json": "new facts",
            "2027-01/economy/v1.restored/edits.json": "old edits",
            "2027-01/economy/v1.restored/facts.json": "old facts",
        },
        [
            {
                "label": "Versions",
                "path": VERSION,
                "name": "v1.restored",
                "put_at": f"{VERSION}.restored",
            }
        ],
    )


def test_an_old_version_returns_to_its_place_beside_other_new_versions(client, root):
    # Arrange
    _version(root, facts="old")
    start(client)
    write(root, "issues/2027-01/economy/v2/facts.json", "new")
    # Act
    back = restore(client).json()["data"]
    # Assert
    assert (_below(root, "issues"), back["beside"]) == (
        {"2027-01/economy/v1/facts.json": "old", "2027-01/economy/v2/facts.json": "new"},
        [],
    )


def test_two_runs_brought_back_one_after_the_other_stay_apart(client, root, project):
    # Arrange
    for text in ("first", "second"):
        _version(root, facts=text)
        start(client, paths=[VERSION])
    _version(root, facts="now")
    runs = [run["id"] for run in start_over.kept_runs(project)]
    # Act
    for run in runs:
        post(client, f"{KEPT}/{run}/restore")
    # Assert
    texts = _below(root, "issues/2027-01/economy")
    assert (texts.pop("v1/facts.json"), sorted(texts), sorted(texts.values())) == (
        "now",
        ["v1.restored-2/facts.json", "v1.restored/facts.json"],
        ["first", "second"],
    )


def test_a_single_file_is_put_beside_the_newer_one(client, root):
    # Arrange
    write(root, "summary.md", "old")
    start(client)
    write(root, "summary.md", "new")
    # Act
    restore(client)
    # Assert
    assert (
        (root / "summary.md").read_text(),
        (root / "summary.restored.md").read_text(),
    ) == ("new", "old")


def test_a_thing_that_went_in_part_is_merged_with_what_never_left(client, root):
    # Arrange
    write(root, f"{VERSION}/parts/source.json", "stays")
    _version(root, facts="old facts", edits="old edits")
    start(client)
    _version(root, facts="new facts")
    # Act
    back = restore(client).json()["data"]
    # Assert
    assert (_below(root, VERSION), [b["label"] for b in back["beside"]]) == (
        {
            "edits.json": "old edits",
            "facts.json": "new facts",
            "facts.restored.json": "old facts",
            "parts/source.json": "stays",
        },
        ["Versions"],
    )


def _allowed_ai(root, path) -> bool:
    """Whether an AI cleared for internal materials may receive the file."""
    return grades.check(root, path, "internal") is None


def test_a_versions_own_record_goes_and_comes_back_with_it(client, root):
    # Arrange
    _version(root, facts="old", source='{"confidentiality": "confidential"}')
    before = _allowed_ai(root, f"{VERSION}/facts.json")
    start(client)
    gone = not (root / VERSION).exists()
    _version(root, facts="new")
    # Act
    restore(client)
    # Assert
    old, new = (f"{VERSION}{end}/facts.json" for end in (".restored", ""))
    assert (
        gone,
        before,
        _allowed_ai(root, old),
        _allowed_ai(root, new),
        (root / VERSION / "source.json").exists(),
    ) == (True, False, False, True, False)


@pytest.mark.parametrize("graded", ["issues/2027-01/economy/v1", f"{VERSION}/facts.json"])
def test_what_is_put_beside_is_not_open_to_more_than_before(client, root, graded):
    # Arrange: a rule for this very path; the new name is not in it.
    _version(root, facts="old")
    grades.set_grade(root, graded, "confidential")
    start(client)
    _version(root, facts="new")
    # Act
    restore(client)
    # Assert
    assert not _allowed_ai(root, f"{VERSION}.restored/facts.json")


def test_what_was_put_beside_goes_with_a_second_start_and_comes_back(client, root):
    # Arrange: v1 is made again and the old one lies beside it.
    _version(root, facts="old", edits="old")
    start(client)
    _version(root, facts="new")
    restore(client)
    before = _below(root, "issues")
    # Act
    start(client)
    gone = _below(root, "issues")
    back = restore(client).json()["data"]
    # Assert
    assert (gone, _below(root, "issues"), back["beside"]) == ({}, before, [])


def test_a_cut_off_run_does_not_mix_with_a_newer_version_either(client, root, owner, project):
    # Arrange: the version has moved, the end came before the run was finished.
    _version(root, facts="old", edits="old")
    with project_work.alone(project.pk):
        run, _record = _kept.new_run(project, owner, [Thing(VERSION, "Versions")])
    kept = run / "files" / VERSION
    kept.parent.mkdir(parents=True)
    (root / VERSION).rename(kept)
    _version(root, facts="new")
    # Act
    restore(client)
    # Assert
    assert _below(root, "issues/2027-01/economy") == {
        "v1/facts.json": "new",
        "v1.restored/edits.json": "old",
        "v1.restored/facts.json": "old",
    }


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
