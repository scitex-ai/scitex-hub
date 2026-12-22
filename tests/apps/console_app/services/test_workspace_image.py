"""Which image a SciTeX Workspace may start on, as the compute node sees it.

Operator policy (2026-12-22): every official image version is kept, a project
runs on its own, and nothing falls back to another. The Hub and the compute
nodes may see the folder of versions at different paths; the map between them
is a setting. The broker admits only the shared image, a kept version or the
user's own container. Real files under tmp_path, no mocks.
"""

from __future__ import annotations

import uuid

import pytest
from django.contrib.auth.models import User
from django.test import override_settings

from apps.workspace.console_app.services import workspace_image as wi
from apps.workspace.console_app.views.terminal.config import (
    SLURM_CONTAINER_PATH,
    SLURM_USER_DATA_ROOT,
)

pytestmark = pytest.mark.django_db

OLD = "sac-scitex-2026-1025-090159"
NEW = "sac-scitex-2026-1222-064419"
NODES = "/node/images"


@pytest.fixture
def images(tmp_path):
    """Two kept ``.sif`` versions and the shared link at the newer; the nodes
    see the folder at :data:`NODES`."""
    root = (tmp_path / "images").resolve()
    root.mkdir()
    for name in (OLD, NEW):
        (root / f"{name}.sif").write_bytes(b"SIF")
    (root / "current-sandbox").symlink_to(f"{NEW}.sif")
    with override_settings(
        SINGULARITY_IMAGE_PATH=str(root / "current-sandbox"),
        SCITEX_HUB_IMAGE_VERSIONS_DIR="",
        SCITEX_HUB_SLURM_IMAGE_VERSIONS_DIR=NODES,
        USER_DATA_ROOT=str(tmp_path / "users"),
    ):
        yield root


def _user_with(container) -> str:
    """A user whose own container is ``container(username)``; the username."""
    user = User.objects.create_user(f"wi-{uuid.uuid4().hex[:8]}")
    user.profile.apptainer_container_path = str(container(user.username))
    user.profile.save(update_fields=["apptainer_container_path"])
    return user.username


# --- the compute node's path -------------------------------------------------


def test_a_kept_version_is_named_as_the_node_sees_it(images):
    # Arrange
    version = images / f"{OLD}.sif"
    # Act
    path = wi.node_path(version)
    # Assert
    assert path == f"{NODES}/{OLD}.sif"


def test_the_shared_image_is_started_by_its_version_not_its_link(images):
    # Arrange
    link = images / "current-sandbox"
    # Act
    path = wi.node_path(link)
    # Assert
    assert path == f"{NODES}/{NEW}.sif"


def test_without_the_map_the_shared_image_starts_from_the_nodes_link(images):
    # Arrange
    link = images / "current-sandbox"
    # Act
    with override_settings(SCITEX_HUB_SLURM_IMAGE_VERSIONS_DIR=""):
        path = wi.node_path(link)
    # Assert
    assert path == SLURM_CONTAINER_PATH


def test_without_the_map_an_older_version_cannot_start(images):
    # Arrange
    version = images / f"{OLD}.sif"
    # Act
    with override_settings(SCITEX_HUB_SLURM_IMAGE_VERSIONS_DIR=""):
        path = wi.node_path(version)
    # Assert
    assert path is None


def test_an_image_that_is_no_kept_version_has_no_node_path(images, tmp_path):
    # Arrange
    stray = tmp_path / "stray.sif"
    stray.write_bytes(b"SIF")
    # Act
    path = wi.node_path(stray)
    # Assert
    assert path is None


def test_a_shared_link_made_on_the_node_is_read_by_its_target_s_name(images):
    # Arrange: the target is the node's path, which does not exist here
    link = images / "current-sandbox"
    link.unlink()
    link.symlink_to(f"{NODES}/{NEW}.sif")
    # Act
    with override_settings(SCITEX_HUB_IMAGE_VERSIONS_DIR=str(images)):
        path = wi.node_path(link)
    # Assert
    assert path == f"{NODES}/{NEW}.sif"


def test_a_container_in_the_user_s_own_folder_is_startable(images, tmp_path):
    # Arrange
    username = _user_with(lambda name: tmp_path / "users" / name / "mine.sif")
    own = tmp_path / "users" / username / "mine.sif"
    # Act
    node = wi.node_path(own, username=username)
    # Assert
    assert node == str(SLURM_USER_DATA_ROOT / username / "mine.sif")


def test_a_container_in_another_user_s_folder_is_not_startable(images, tmp_path):
    # Arrange
    path = tmp_path / "users" / "victim" / "their.sif"
    username = _user_with(lambda name: path)
    # Act
    node = wi.node_path(path, username=username)
    # Assert
    assert node is None


# --- what the broker admits --------------------------------------------------


def test_the_broker_admits_a_kept_version(images):
    # Arrange
    requested = f"{NODES}/{OLD}.sif"
    # Act
    admitted = wi.admit("nobody", requested)
    # Assert
    assert (admitted.node, admitted.hub) == (requested, str(images / f"{OLD}.sif"))


def test_the_broker_admits_the_shared_image(images):
    # Arrange
    requested = SLURM_CONTAINER_PATH
    # Act
    admitted = wi.admit("nobody", requested)
    # Assert
    assert admitted.hub == str(images / f"{NEW}.sif")


@pytest.mark.parametrize(
    "requested",
    [
        "",
        "/etc",
        "docker://evil/image",
        f"{NODES}/../secret.sif",
        f"{NODES}/no-such-version.sif",
        f"{NODES}/current-sandbox",
    ],
)
def test_the_broker_refuses_any_other_path(images, requested):
    # Arrange
    username = "nobody"
    # Act
    refuse = pytest.raises(wi.ImageRefused)
    # Assert
    with refuse:
        wi.admit(username, requested)


def test_the_broker_admits_the_user_s_own_container(images, tmp_path):
    # Arrange
    username = _user_with(lambda name: tmp_path / "users" / name / "mine.sif")
    requested = str(SLURM_USER_DATA_ROOT / username / "mine.sif")
    # Act
    admitted = wi.admit(username, requested)
    # Assert
    assert admitted.hub == str(tmp_path / "users" / username / "mine.sif")


def test_the_broker_refuses_another_user_s_own_container(images, tmp_path):
    # Arrange
    owner = _user_with(lambda name: tmp_path / "users" / name / "mine.sif")
    requested = str(SLURM_USER_DATA_ROOT / owner / "mine.sif")
    # Act
    refuse = pytest.raises(wi.ImageRefused)
    # Assert
    with refuse:
        wi.admit("someone-else", requested)
