"""An allocation's image is recorded when it starts.

Operator decision (2026-12-22): a project runs on the official image version
it was created with. A Workspace's instance runs the image recorded when its
allocation started (``user_workspace`` compares it with the project's).
Real folders under tmp_path; no mocks.
"""

from __future__ import annotations


import pytest
from django.test import override_settings

from apps.workspace.console_app.models import WorkloadSession
from apps.workspace.console_app.services.apptainer_runner import (
    ALLOCATION_IMAGE_TAG,
    current_allocation_image,
    recorded_allocation_image,
)

pytestmark = pytest.mark.django_db

@pytest.fixture
def images(tmp_path):
    root = (tmp_path / "singularity").resolve()
    for name in ("sandbox-20261201_090000", "sandbox-20261222_090000"):
        (root / name).mkdir(parents=True)
    link = root / "current-sandbox"
    link.symlink_to("sandbox-20261222_090000")
    with override_settings(SINGULARITY_IMAGE_PATH=str(link)):
        yield root


# --- what an allocation is known to run ------------------------------------


def _allocation_row(job_id: str, image: str | None) -> WorkloadSession:
    """The terminal allocation's row, recording *image* (``None``: no record)."""
    tags = {"scitex.allocation": "a1"}
    if image is not None:
        tags[ALLOCATION_IMAGE_TAG] = image
    return WorkloadSession.objects.create(
        workload=WorkloadSession.WORKLOAD_TERMINAL,
        scheduler=WorkloadSession.SCHEDULER_SLURM,
        scheduler_job_id=job_id,
        host="hub",
        tags=tags,
    )


def test_the_recorded_image_is_the_one_kept_at_the_start(images):
    # Arrange
    older = str(images / "sandbox-20261201_090000")
    _allocation_row("7002", older)
    # Act
    recorded = recorded_allocation_image("7002")
    # Assert
    assert recorded == older


def test_a_job_without_a_record_has_no_recorded_image(images):
    # Arrange
    _allocation_row("7006", None)
    # Act
    recorded = recorded_allocation_image("7006")
    # Assert
    assert recorded is None


def test_a_job_without_a_row_has_no_recorded_image(images):
    # Arrange: no row for job 7008
    # Act
    recorded = recorded_allocation_image("7008")
    # Assert
    assert recorded is None


def test_the_current_allocation_image_is_the_link_s_target(images):
    # Arrange
    expected = str(images / "sandbox-20261222_090000")
    # Act
    image = current_allocation_image()
    # Assert
    assert image == expected
