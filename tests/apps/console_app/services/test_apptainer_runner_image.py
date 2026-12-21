"""The local ``apptainer exec`` runs the image it is given; attach only on the same image.

Operator decision (2026-12-22): a project runs on the official image version
it was created with. The allocation's instance runs the shared image
(``current-sandbox``), so a run attaches to it only when that is the
project's image. Real folders under tmp_path; no mocks.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from django.test import override_settings

from apps.workspace.console_app.services.apptainer_runner import (
    allocation_cmd,
    allocation_runs,
)

pytestmark = pytest.mark.django_db

_INNER = ["python", "-c", "print(1)"]
_PROJECT = Path("/srv/data/users/owner/proj/lab")


@pytest.fixture
def images(tmp_path):
    root = (tmp_path / "singularity").resolve()
    for name in ("sandbox-20261201_090000", "sandbox-20261222_090000"):
        (root / name).mkdir(parents=True)
    link = root / "current-sandbox"
    link.symlink_to("sandbox-20261222_090000")
    with override_settings(SINGULARITY_IMAGE_PATH=str(link)):
        yield root


def test_without_a_job_the_given_image_is_run(images):
    # Arrange
    pinned = str(images / "sandbox-20261201_090000")
    # Act
    cmd = allocation_cmd("alice", _INNER, _PROJECT, [], container_path=pinned)
    # Assert
    assert cmd[cmd.index("--") + 1] == pinned


def test_the_allocation_runs_the_version_current_sandbox_points_at(images):
    # Arrange
    current = str(images / "sandbox-20261222_090000")
    # Act
    same = allocation_runs(current)
    # Assert
    assert same is True


def test_the_allocation_does_not_run_an_older_kept_version(images):
    # Arrange
    older = str(images / "sandbox-20261201_090000")
    # Act
    same = allocation_runs(older)
    # Assert
    assert same is False
