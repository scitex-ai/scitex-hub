"""A project runs on the official image version it was created with.

Operator decision (2026-12-22): every official Apptainer image version is
kept, never overwritten; each project uses the version that was latest when
it was created, fixed but switchable, and the ID shown is readable.

Real folders under tmp_path: kept versions named like the official ones, the
``current-sandbox`` symlink at the newest, and a project folder holding its
``.scitex/agent/tools.yaml`` record. Settings come from ``override_settings``.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import override_settings

from apps.infra.project_app.services.agent_environment import (
    find_image_version,
    image_id,
    image_label,
    image_versions_dir,
    kept_versions,
    project_image,
    record_environment,
    recorded_image,
    run_note,
)
from apps.workspace.console_app.services.user_workspace import (
    WorkspaceUnavailable,
)

OLD = "sandbox-20261201_090000"
NEW = "sandbox-20261222_090000"


@pytest.fixture
def images(tmp_path):
    """Two kept versions and ``current-sandbox`` at the newer, as on dev."""
    root = tmp_path / "singularity"
    for name in (OLD, NEW):
        (root / name).mkdir(parents=True)
    root = root.resolve()  # paths compare as the resolver finds them
    link = root / "current-sandbox"
    link.symlink_to(NEW)
    with override_settings(SINGULARITY_IMAGE_PATH=str(link)):
        yield root


def _project(tmp_path: Path, version: str | None) -> Path:
    """A project folder, recorded at *version* (``None``: no record)."""
    root = tmp_path / "proj" / uuid.uuid4().hex
    root.mkdir(parents=True)
    if version is not None:
        record_environment(root, image={"image": "x", "version": version})
    return root


# --- pinned ---------------------------------------------------------------


def test_a_recorded_older_version_is_the_pinned_source(images, tmp_path):
    # Arrange
    project = _project(tmp_path, OLD)
    # Act
    image = project_image(project)
    # Assert
    assert image["source"] == "pinned"


def test_a_recorded_older_version_runs_its_own_folder(images, tmp_path):
    # Arrange
    project = _project(tmp_path, OLD)
    # Act
    image = project_image(project)
    # Assert
    assert image["path"] == str(images / OLD)


def test_the_pinned_id_is_the_version_name(images, tmp_path):
    # Arrange
    project = _project(tmp_path, OLD)
    # Act
    image = project_image(project)
    # Assert
    assert image["id"] == OLD


def test_a_project_recorded_at_the_current_version_is_pinned_to_it(images, tmp_path):
    # Arrange
    project = _project(tmp_path, NEW)
    # Act
    image = project_image(project)
    # Assert
    assert (image["source"], image["path"]) == ("pinned", str(images / NEW))


def test_a_kept_sif_version_is_found(images, tmp_path):
    # Arrange
    (images / "scitex-20261101.sif").write_bytes(b"SIF")
    project = _project(tmp_path, "scitex-20261101")
    # Act
    image = project_image(project)
    # Assert
    assert image["path"] == str(images / "scitex-20261101.sif")


def test_the_versions_folder_setting_wins(images, tmp_path):
    # Arrange
    elsewhere = tmp_path / "kept"
    (elsewhere / OLD).mkdir(parents=True)
    project = _project(tmp_path, OLD)
    # Act
    with override_settings(SCITEX_HUB_IMAGE_VERSIONS_DIR=str(elsewhere)):
        image = project_image(project)
    # Assert
    assert image["path"] == str(elsewhere / OLD)


def test_by_default_the_versions_are_the_current_image_s_siblings(images):
    # Arrange
    expected = images.resolve()
    # Act
    with override_settings(SCITEX_HUB_IMAGE_VERSIONS_DIR=""):
        root = image_versions_dir()
    # Assert
    assert root == expected


# --- current --------------------------------------------------------------


def test_a_project_without_a_record_runs_the_current_image(images, tmp_path):
    # Arrange
    project = _project(tmp_path, None)
    # Act
    image = project_image(project)
    # Assert
    assert (image["source"], image["path"]) == (
        "current",
        str(images / "current-sandbox"),
    )


def test_the_current_id_is_the_version_the_link_points_at(images, tmp_path):
    # Arrange
    project = _project(tmp_path, None)
    # Act
    image = project_image(project)
    # Assert
    assert image["id"] == NEW


# --- a recorded version no longer kept: a failure, never another image ----
# Operator ruling 2026-12-22 (uid 3403): "no odd fallbacks".

GONE = "sandbox-20250101_000000"


def _gone(tmp_path) -> WorkspaceUnavailable:
    project = _project(tmp_path, GONE)
    try:
        project_image(project)
    except WorkspaceUnavailable as exc:
        return exc
    raise AssertionError("project_image ran a project whose version is gone")


def test_a_recorded_version_gone_from_disk_is_a_failure(images, tmp_path):
    # Arrange: the fixtures above
    # Act
    exc = _gone(tmp_path)
    # Assert
    assert isinstance(exc, WorkspaceUnavailable)


def test_the_failure_names_the_missing_version(images, tmp_path):
    # Arrange: the fixtures above
    # Act
    exc = _gone(tmp_path)
    # Assert
    assert exc.reason == f"{GONE} is no longer kept; choose another version."


def test_the_failure_says_where_the_version_is_changed(images, tmp_path):
    # Arrange: the fixtures above
    # Act
    exc = _gone(tmp_path)
    # Assert
    assert "Settings" in exc.fix


def test_the_ai_s_note_says_why_the_tools_cannot_run(images, tmp_path):
    # Arrange
    project = _project(tmp_path, GONE)
    # Act
    note = run_note(project)
    # Assert
    assert note.startswith(
        f"SciTeX tools of this project cannot run: Apptainer image {GONE} is no longer kept"
    )


def test_a_record_naming_a_path_outside_the_versions_is_not_followed(images):
    # Arrange
    version = "../singularity"
    # Act
    found = find_image_version(version, images)
    # Assert
    assert found is None


# --- user -----------------------------------------------------------------


@pytest.mark.django_db
def test_the_user_s_own_container_wins_over_the_pinned_one(images, tmp_path):
    # Arrange
    own = tmp_path / "mine" / "my-image.sif"
    own.parent.mkdir()
    own.write_bytes(b"SIF")
    user = User.objects.create_user(f"img-{uuid.uuid4().hex[:8]}")
    user.profile.apptainer_container_path = str(own)
    user.profile.save(update_fields=["apptainer_container_path"])
    project = _project(tmp_path, OLD)
    # Act
    image = project_image(project, username=user.username)
    # Assert
    assert (image["source"], image["id"], image["path"]) == (
        "user",
        "my-image",
        str(own),
    )


@pytest.mark.django_db
def test_a_user_without_an_own_container_gets_the_pinned_one(images, tmp_path):
    # Arrange
    user = User.objects.create_user(f"img-{uuid.uuid4().hex[:8]}")
    project = _project(tmp_path, OLD)
    # Act
    image = project_image(project, username=user.username)
    # Assert
    assert image["source"] == "pinned"


# --- the ID as shown ------------------------------------------------------


@pytest.mark.parametrize("version", ["", None])
def test_a_project_without_a_version_shows_the_shared_image_s_id(
    images, tmp_path, version
):
    # Arrange
    project = _project(tmp_path, version)
    # Act
    label = image_label(project_image(project))
    # Assert
    assert label == f"{NEW} (current)"


def test_a_link_whose_target_is_not_here_still_names_the_version(images, tmp_path):
    # Arrange: a link made on the compute node, to its own path
    link = images / "current-sandbox"
    link.unlink()
    link.symlink_to("/node/images/sac-scitex-2026-1222-064419.sif")
    # Act
    image = project_image(_project(tmp_path, None))
    # Assert
    assert image["id"] == "sac-scitex-2026-1222-064419"


def test_a_shared_image_that_cannot_be_seen_is_not_named_by_its_link(tmp_path):
    # Arrange
    missing = tmp_path / "current-sandbox"
    # Act
    with override_settings(SINGULARITY_IMAGE_PATH=str(missing)):
        label = image_label(project_image(_project(tmp_path, None)))
    # Assert
    assert label == "unversioned (current)"


def test_only_versions_are_listed_newest_first(images):
    # Arrange: a build folder and a link beside them
    (images / "build-scripts").mkdir()
    # Act
    ids = [image_id(path) for path in kept_versions()]
    # Assert
    assert ids == [NEW, OLD]


def test_a_new_project_records_the_real_id(images, tmp_path):
    # Arrange
    root = tmp_path / "new-project"
    root.mkdir()
    # Act
    record_environment(root)
    # Assert
    assert recorded_image(root)["version"] == NEW


def test_a_sif_s_id_drops_the_suffix():
    # Arrange
    path = "/srv/images/scitex-20261101.sif"
    # Act
    found = image_id(path)
    # Assert
    assert found == "scitex-20261101"


def test_the_label_is_the_id_and_its_source():
    # Arrange
    image = {"id": OLD, "source": "pinned"}
    # Act
    label = image_label(image)
    # Assert
    assert label == f"{OLD} (pinned)"


def test_the_ai_s_note_names_the_pinned_image(images, tmp_path):
    # Arrange
    project = _project(tmp_path, OLD)
    # Act
    note = run_note(project)
    # Assert
    assert (
        note == f"SciTeX tools of this project run on Apptainer image {OLD} (pinned)."
    )
