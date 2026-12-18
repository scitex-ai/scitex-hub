"""Re-review 2, R1: a poll before the job id exists must not orphan the job.

The launcher writes the job id only after the helper's sbatch returns. A
status poll in that window used to finish the row ("lost"), and the submit
then wrote its job id into the stopped row: a running job nobody tracked.
Real fake-SLURM on PATH for the poll; the REAL helper for the cancel.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.workspace.console_app.models import ProjectService
from apps.workspace.console_app.services.jupyter_lab import refresh_status

from .conftest import jupyter_settings, make_service
from .test_review_fixes_hub import _cancelled_sids, _row, configured, helper  # noqa: F401

pytestmark = pytest.mark.django_db

OUT = {"job_id": "5555", "socket_path": "/x/run/jupyter.sock", "log_path": "/x/log"}


@pytest.fixture
def slurm(settings, fake_slurm, upstream, closed_port):
    jupyter_settings(settings, [upstream.port, closed_port])
    return fake_slurm


def _no_job_id(project, upstream):
    return make_service(
        project, upstream.port, status="starting", fresh=False, slurm_job_id=""
    )


def test_r1_a_new_isolated_row_without_a_job_id_stays_starting(
    slurm, project, upstream
):
    # Arrange: the launcher is still inside the helper's sbatch.
    service = _no_job_id(project, upstream)
    # Act
    status = refresh_status(service)
    # Assert
    assert status == "starting"


def test_r1_a_row_without_a_job_id_past_the_grace_is_finished_as_lost(
    slurm, project, upstream
):
    # Arrange: a submit that never came back.
    service = _no_job_id(project, upstream)
    ProjectService.objects.filter(pk=service.pk).update(
        started_at=timezone.now() - timedelta(hours=1)
    )
    service.refresh_from_db()
    # Act
    status = refresh_status(service)
    # Assert
    assert status == "stopped"


@pytest.fixture
def submit_into_stopped_row(configured, owner, project):  # noqa: F811
    """The row was stopped while sbatch ran; then the submit result arrives."""
    from apps.workspace.console_app.services.jupyter_lab._isolated import record_submit

    service = _row(project, owner, slurm_job_id="")
    ProjectService.objects.filter(pk=service.pk).update(status="stopped")
    service.refresh_from_db()
    error = None
    try:
        record_submit(service, OUT)
    except ValidationError as exc:
        error = exc
    return service, error, configured


def test_r1_a_submit_into_a_stopped_row_is_refused(submit_into_stopped_row):
    # Arrange
    _, error, _ = submit_into_stopped_row
    # Act
    refused = isinstance(error, ValidationError)
    # Assert
    assert refused


def test_r1_a_submit_into_a_stopped_row_cancels_the_job(submit_into_stopped_row):
    # Arrange
    service, _, helper_ = submit_into_stopped_row
    # Act
    cancelled = _cancelled_sids(helper_)
    # Assert
    assert str(service.service_id) in cancelled


def test_r1_the_job_of_a_refused_submit_stays_recorded(submit_into_stopped_row):
    # Arrange
    service, _, _ = submit_into_stopped_row
    # Act
    job_id = ProjectService.objects.get(pk=service.pk).config.get("slurm_job_id")
    # Assert
    assert job_id == "5555"


def test_r1_a_submit_into_an_active_row_is_recorded(configured, owner, project):  # noqa: F811
    # Arrange
    from apps.workspace.console_app.services.jupyter_lab._isolated import record_submit

    service = _row(project, owner, slurm_job_id="")
    # Act
    record_submit(service, OUT)
    # Assert
    assert ProjectService.objects.get(pk=service.pk).config["slurm_job_id"] == "5555"
