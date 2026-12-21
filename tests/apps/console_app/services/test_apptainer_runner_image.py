"""The local ``apptainer exec`` runs the image it is given; attach only on the same image.

Operator decision (2026-12-22): a project runs on the official image version
it was created with. The allocation's instance runs the shared image
(``current-sandbox``), so a run attaches to it only when that is the
project's image. Real folders under tmp_path; no mocks.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from django.test import override_settings

from apps.workspace.console_app.models import WorkloadSession
from apps.workspace.console_app.services import apptainer_runner
from apps.workspace.console_app.services.apptainer_runner import (
    ALLOCATION_IMAGE_TAG,
    allocation_cmd,
    allocation_runs,
    current_allocation_image,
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


# --- which image the allocation it would attach to runs ---------------------


def _jobs(*job_ids):
    """A ``find_jobs``: the user's SLURM jobs, as squeue would list them."""
    return lambda username: list(job_ids)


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


def test_a_project_on_the_recorded_image_attaches(images):
    # Arrange
    current = str(images / "sandbox-20261222_090000")
    _allocation_row("7001", current)
    # Act
    same = allocation_runs(current, "alice", find_jobs=_jobs("7001"))
    # Assert
    assert same is True


def test_an_allocation_started_before_the_link_moved_keeps_its_old_image(images):
    # Arrange
    older = str(images / "sandbox-20261201_090000")
    _allocation_row("7002", older)
    # Act
    same = allocation_runs(older, "alice", find_jobs=_jobs("7002"))
    # Assert
    assert same is True


def test_a_project_on_the_new_image_does_not_attach_to_an_old_allocation(images):
    # Arrange
    _allocation_row("7003", str(images / "sandbox-20261201_090000"))
    current = str(images / "sandbox-20261222_090000")
    # Act
    same = allocation_runs(current, "alice", find_jobs=_jobs("7003"))
    # Assert
    assert same is False


def test_the_job_it_would_attach_to_is_the_first(images):
    # Arrange
    current = str(images / "sandbox-20261222_090000")
    _allocation_row("7004", str(images / "sandbox-20261201_090000"))
    _allocation_row("7005", current)
    # Act
    same = allocation_runs(current, "alice", find_jobs=_jobs("7004", "7005"))
    # Assert
    assert same is False


def test_without_a_record_the_current_image_is_compared(images):
    # Arrange
    _allocation_row("7006", None)
    current = str(images / "sandbox-20261222_090000")
    # Act
    same = allocation_runs(current, "alice", find_jobs=_jobs("7006"))
    # Assert
    assert same is True


def test_without_a_record_an_older_kept_version_does_not_attach(images):
    # Arrange
    _allocation_row("7007", None)
    older = str(images / "sandbox-20261201_090000")
    # Act
    same = allocation_runs(older, "alice", find_jobs=_jobs("7007"))
    # Assert
    assert same is False


def test_a_job_without_a_row_compares_the_current_image(images):
    # Arrange
    current = str(images / "sandbox-20261222_090000")
    # Act
    same = allocation_runs(current, "alice", find_jobs=_jobs("7008"))
    # Assert
    assert same is True


def test_without_a_job_the_current_image_is_compared(images):
    # Arrange
    older = str(images / "sandbox-20261201_090000")
    # Act
    same = allocation_runs(older, "alice", find_jobs=_jobs())
    # Assert
    assert same is False


def test_a_missing_record_is_logged_once_per_job(images, caplog):
    # Arrange
    _allocation_row("7009", None)
    current = str(images / "sandbox-20261222_090000")
    caplog.set_level(logging.INFO, logger=apptainer_runner.__name__)
    # Act
    for _ in range(3):
        allocation_runs(current, "alice", find_jobs=_jobs("7009"))
    # Assert
    assert sum("7009" in r.getMessage() for r in caplog.records) == 1


def test_the_current_allocation_image_is_the_link_s_target(images):
    # Arrange
    expected = str(images / "sandbox-20261222_090000")
    # Act
    image = current_allocation_image()
    # Assert
    assert image == expected
