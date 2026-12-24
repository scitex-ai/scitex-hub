"""Honest status: SLURM state AND a health probe decide ``running``.

Fake SLURM on PATH, a real loopback HTTP server standing in for Jupyter.
"""

from __future__ import annotations

import pytest

from apps.workspace.console_app.models import ProjectService, WorkloadSession
from apps.workspace.console_app.services.jupyter_lab import refresh_status
from apps.workspace.console_app.services.project_service_manager import (
    ProjectServiceManager,
)
from apps.workspace.console_app.services.slurm.tags import SlurmTags
from apps.workspace.console_app.services.workload_sessions import (
    begin_workload,
    bind_job,
)

from .conftest import TOKEN, jupyter_settings, make_service

pytestmark = pytest.mark.django_db


@pytest.fixture
def slurm(settings, fake_slurm, upstream, closed_port):
    jupyter_settings(settings, [upstream.port, closed_port])
    return fake_slurm


def _starting(project, port):
    return make_service(project, port, status="starting", fresh=False)


def _with_workload(service):
    row = begin_workload(
        user_id=service.user_id,
        tags=SlurmTags.for_project(service.project_id),
        workload=WorkloadSession.WORKLOAD_SERVICE,
    )
    bind_job(row, service.config["slurm_job_id"])
    return row


def test_pending_job_is_starting(slurm, project, upstream):
    # Arrange
    slurm.set(FAKE_SQUEUE_STATE="PENDING")
    service = _starting(project, upstream.port)
    # Act
    status = refresh_status(service)
    # Assert
    assert status == "starting"


def test_running_job_that_does_not_answer_is_starting(slurm, project, closed_port):
    # Arrange
    service = _starting(project, closed_port)
    # Act
    status = refresh_status(service)
    # Assert
    assert status == "starting"


def test_running_job_that_answers_is_running(slurm, project, upstream):
    # Arrange
    service = _starting(project, upstream.port)
    # Act
    status = refresh_status(service)
    # Assert
    assert status == "running"


def test_running_status_is_saved(slurm, project, upstream):
    # Arrange
    service = _starting(project, upstream.port)
    # Act
    refresh_status(service)
    # Assert
    assert ProjectService.objects.get(pk=service.pk).status == "running"


def test_probe_asks_jupyter_status_with_the_token(slurm, project, upstream):
    # Arrange
    service = _starting(project, upstream.port)
    # Act
    refresh_status(service)
    # Assert
    assert upstream.requests[0]["headers"]["Authorization"] == f"token {TOKEN}"


def test_probe_asks_the_status_api_under_base_url(slurm, project, upstream):
    # Arrange
    service = _starting(project, upstream.port)
    # Act
    refresh_status(service)
    # Assert
    assert upstream.requests[0]["path"] == "/alice/eeg/jupyter/api/status"


def test_running_service_whose_probe_now_fails_drops_to_starting(
    slurm, project, closed_port
):
    # Arrange
    service = make_service(project, closed_port, status="running", fresh=False)
    # Act
    status = refresh_status(service)
    # Assert
    assert status == "starting"


def test_gateway_that_is_not_the_configured_one_is_never_probed(
    slurm, project, upstream
):
    # Arrange
    service = make_service(
        project, upstream.port, status="starting", fresh=False, gateway_host="10.0.0.9"
    )
    # Act
    status = refresh_status(service)
    # Assert
    assert status == "starting"


def test_job_gone_before_ever_answering_is_error(slurm, project, upstream):
    # Arrange
    slurm.set(FAKE_SQUEUE_STATE="GONE")
    service = _starting(project, upstream.port)
    # Act
    status = refresh_status(service)
    # Assert
    assert status == "error"


def test_job_gone_after_it_was_healthy_is_stopped(slurm, project, upstream):
    # Arrange
    slurm.set(FAKE_SQUEUE_STATE="GONE")
    service = make_service(
        project, upstream.port, status="running", fresh=False, healthy=True
    )
    # Act
    status = refresh_status(service)
    # Assert
    assert status == "stopped"


@pytest.mark.parametrize("state", ["FAILED", "CANCELLED", "TIMEOUT", "COMPLETED"])
def test_ended_job_states_are_not_running(slurm, project, upstream, state):
    # Arrange
    slurm.set(FAKE_SQUEUE_STATE=state)
    service = _starting(project, upstream.port)
    # Act
    status = refresh_status(service)
    # Assert
    assert status == "error"


def test_job_gone_closes_the_workload(slurm, project, upstream):
    # Arrange
    slurm.set(FAKE_SQUEUE_STATE="GONE")
    service = _starting(project, upstream.port)
    row = _with_workload(service)
    # Act
    refresh_status(service)
    # Assert
    assert WorkloadSession.objects.get(pk=row.pk).stopped_at is not None


def test_row_without_a_slurm_job_is_closed_as_stopped(slurm, project, upstream):
    # Arrange: a legacy row. A NEW isolated row without a job id is still in
    # its submit and stays starting (re-review 2 R1, test_submit_race.py).
    service = make_service(
        project, upstream.port, status="running", slurm_job_id=None, isolation=None
    )
    # Act
    status = refresh_status(service)
    # Assert
    assert status == "stopped"


def test_stop_cancels_a_legacy_rows_slurm_job(slurm, owner, project, upstream):
    # Arrange: rows not started by the helper are cancelled with scancel.
    service = make_service(project, upstream.port, isolation=None)
    # Act
    ProjectServiceManager().stop_service(owner, str(service.service_id))
    # Assert
    assert slurm.calls("scancel")[0]["argv"] == ["4242"]


def test_stop_marks_the_service_stopped(slurm, owner, project, upstream):
    # Arrange
    service = make_service(project, upstream.port, isolation=None)
    # Act
    ProjectServiceManager().stop_service(owner, str(service.service_id))
    # Assert
    assert ProjectService.objects.get(pk=service.pk).status == "stopped"


def test_stop_closes_the_workload_as_a_user_stop(slurm, owner, project, upstream):
    # Arrange
    service = make_service(project, upstream.port, isolation=None)
    row = _with_workload(service)
    # Act
    ProjectServiceManager().stop_service(owner, str(service.service_id))
    # Assert
    assert WorkloadSession.objects.get(pk=row.pk).stop_reason == "user"


def test_idle_cleanup_cancels_a_legacy_rows_slurm_job(slurm, project, upstream):
    # Arrange: rows not started by the helper are cancelled with scancel.
    service = make_service(project, upstream.port, isolation=None)
    ProjectService.objects.filter(pk=service.pk).update(
        last_accessed=service.started_at.replace(year=2000)
    )
    # Act
    ProjectServiceManager().cleanup_idle_services(idle_hours=1)
    # Assert
    assert slurm.calls("scancel")[0]["argv"] == ["4242"]


def test_idle_cleanup_closes_the_workload_as_idle(slurm, project, upstream):
    # Arrange
    service = make_service(project, upstream.port, isolation=None)
    row = _with_workload(service)
    ProjectService.objects.filter(pk=service.pk).update(
        last_accessed=service.started_at.replace(year=2000)
    )
    # Act
    ProjectServiceManager().cleanup_idle_services(idle_hours=1)
    # Assert
    assert WorkloadSession.objects.get(pk=row.pk).stop_reason == "idle"


@pytest.mark.parametrize("healthy, counted", [(False, False), (True, True)])
def test_a_start_that_failed_is_kept_out_of_the_usage(
    slurm, project, upstream, healthy, counted
):
    # Arrange: the job is gone; it answered before, or it never did
    slurm.set(FAKE_SQUEUE_STATE="NODE_FAIL")
    service = _starting(project, upstream.port)
    service.config = {**service.config, "healthy": healthy}
    service.save(update_fields=["config"])
    row = _with_workload(service)
    # Act
    refresh_status(service)
    row.refresh_from_db()
    # Assert
    assert (WorkloadSession.FAULT_TAG not in row.tags) is counted
