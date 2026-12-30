"""Free-usage abuse caps are ENFORCED at their boundaries (card
hub-ux-free-abuse-caps-20261204). Every value is read from
config/settings/quotas.py (per-user overrides in console_app.UserQuota).

Real models, real gate — no mocks.
"""

from __future__ import annotations

import json

import pytest
from django.test import Client

pytestmark = pytest.mark.django_db


def _quota(user, **fields):
    from apps.workspace.console_app.models import UserQuota

    row, _ = UserQuota.objects.update_or_create(user=user, defaults=fields)
    return row


@pytest.fixture
def project(user):
    from apps.infra.project_app.models import Project

    return Project.objects.create(name="caps", slug="caps", owner=user)


# ------------------------------------------------------------ job resources


def test_a_job_asking_for_more_cpus_than_the_cap_is_refused(user):
    # Arrange
    from apps.infra.spend_app.services import gate
    from config.settings.quotas import SLURM_QUOTAS

    cap = int(SLURM_QUOTAS["max_cpus_per_job"])
    # Act
    call = lambda: gate.check_job_quota(  # noqa: E731
        user, cpus=cap + 1, memory_gb=1, time_limit_seconds=60, partition="compute"
    )
    # Assert
    with pytest.raises(gate.Refused, match=f"at most {cap} CPUs"):
        call()


def test_the_daily_cpu_hour_cap_refuses_new_compute(user):
    # Arrange
    from apps.infra.spend_app.services import gate

    _quota(user, slurm_max_cpu_hours_daily=0)
    # Act
    call = lambda: gate.require_compute(user)  # noqa: E731
    # Assert
    with pytest.raises(gate.Refused, match="CPU-hours today"):
        call()


def test_new_compute_is_allowed_under_the_daily_cap(user):
    # Arrange
    from apps.infra.spend_app.services import gate

    _quota(user, slurm_max_cpu_hours_daily=1)
    # Act
    status = gate.require_compute(user)
    # Assert
    assert status is not None


def test_todays_core_hours_count_toward_the_daily_cap(user, workload):
    # Arrange
    from apps.infra.spend_app.services import usage

    workload(cpus=2, hours=0.5, kind="job")
    # Act
    hours = usage.cpu_hours_today(user)
    # Assert
    assert 0 < hours <= 1


# ------------------------------------------------------------- queued jobs


def test_the_queued_jobs_cap_refuses_a_new_background_job(user, project):
    # Arrange
    from apps.infra.platform_app.models import PlatformJob
    from apps.infra.platform_app.services.jobqueue.executor import JobQueue
    from apps.infra.spend_app.services import gate

    _quota(user, slurm_max_queued_jobs=2)
    for _ in range(2):
        PlatformJob.objects.create(
            app_name="a", job_name="j", project=project, owner=user
        )
    # Act
    call = lambda: JobQueue().submit("a", "j", project, user)  # noqa: E731
    # Assert
    with pytest.raises(gate.Refused, match="2 job\\(s\\) queued or running"):
        call()


def test_finished_jobs_do_not_count_against_the_queue(user, project):
    # Arrange
    from apps.infra.platform_app.models import PlatformJob
    from apps.infra.spend_app.services import gate

    _quota(user, slurm_max_queued_jobs=1)
    PlatformJob.objects.create(
        app_name="a",
        job_name="j",
        project=project,
        owner=user,
        status=PlatformJob.Status.COMPLETED,
    )
    # Act
    result = gate.check_queue_quota(user)
    # Assert
    assert result is None


# ------------------------------------------------------------ writer compile


def test_a_compile_timeout_is_clamped_to_the_cap(user):
    # Arrange
    from apps.workspace.writer_app.views.editor.api.compilation import (
        _compile_admission,
    )
    from config.settings.quotas import SLURM_QUOTAS

    # Act
    timeout, refused = _compile_admission(user, 10**6)
    # Assert
    assert (timeout, refused) == (int(SLURM_QUOTAS["compile_max_seconds"]), None)


def test_a_second_concurrent_compile_is_refused(user):
    # Arrange
    from apps.workspace.writer_app.views.editor.api.compilation import (
        COMPILATION_JOBS,
        _compile_admission,
    )

    COMPILATION_JOBS["uxpq-running"] = {"user_id": user.id, "status": "running"}
    try:
        # Act
        _timeout, refused = _compile_admission(user, 60)
    finally:
        COMPILATION_JOBS.pop("uxpq-running", None)
    # Assert
    assert (refused.status_code, json.loads(refused.content)["error"]) == (
        429,
        "quota_exceeded",
    )


def test_a_compile_is_refused_at_the_daily_cpu_hour_cap(user):
    # Arrange
    from apps.workspace.writer_app.views.editor.api.compilation import (
        _compile_admission,
    )

    _quota(user, slurm_max_cpu_hours_daily=0)
    # Act
    _timeout, refused = _compile_admission(user, 60)
    # Assert
    assert refused.status_code == 403


# ---------------------------------------------------------------- API keys


def test_an_api_key_beyond_the_cap_is_refused(user):
    # Arrange
    from apps.infra.accounts_app.models import APIKey, APIKeyLimitReached

    _quota(user, max_api_keys=1)
    APIKey.create_key(user, "one")
    # Act
    call = lambda: APIKey.create_key(user, "two")  # noqa: E731
    # Assert
    with pytest.raises(APIKeyLimitReached, match="1 active API keys"):
        call()


def test_a_revoked_api_key_frees_a_slot(user):
    # Arrange
    from apps.infra.accounts_app.models import APIKey

    _quota(user, max_api_keys=1)
    first, _secret = APIKey.create_key(user, "one")
    first.is_active = False
    first.save(update_fields=["is_active"])
    # Act
    second, _secret2 = APIKey.create_key(user, "two")
    # Assert
    assert APIKey.live_count(user) == 1


def test_the_hub_api_answers_409_past_the_api_key_cap(user):
    # Arrange
    from apps.infra.accounts_app.models import APIKey

    _quota(user, max_api_keys=1)
    _row, raw = APIKey.create_key(user, "w", scopes=["hub:tokens:write"])
    # Act
    response = Client().post(
        "/api/v1/hub/tokens",
        json.dumps({"name": "another", "scopes": ["hub:tokens:write"]}),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="k-1",
        HTTP_AUTHORIZATION=f"Bearer {raw}",
    )
    # Assert
    assert response.status_code == 409


# ----------------------------------------------------------- collaborators


def test_accepting_an_invitation_past_the_collaborator_cap_is_refused(
    user, project, django_user_model
):
    # Arrange
    from apps.infra.project_app.models import ProjectInvitation, ProjectMembership
    from apps.infra.spend_app.services import gate

    _quota(user, max_collaborators_per_project=0)
    guest = django_user_model.objects.create_user(username="guest-caps")
    invitation = ProjectInvitation.objects.create(
        project=project, invited_user=guest, invited_by=user
    )
    # Act
    try:
        invitation.accept()
        refused = False
    except gate.Refused:
        refused = True
    # Assert
    assert (
        refused,
        ProjectMembership.objects.filter(project=project, user=guest).exists(),
    ) == (True, False)


def test_pending_invitations_count_toward_the_collaborator_cap(
    user, project, django_user_model
):
    # Arrange
    from apps.infra.project_app.models import ProjectInvitation
    from apps.infra.spend_app.services import gate

    _quota(user, max_collaborators_per_project=1)
    guest = django_user_model.objects.create_user(username="guest-pending")
    ProjectInvitation.objects.create(
        project=project, invited_user=guest, invited_by=user
    )
    # Act
    call = lambda: gate.check_collaborator_quota(  # noqa: E731
        project, pending_invites=True
    )
    # Assert
    with pytest.raises(gate.Refused):
        call()


# ------------------------------------------------------- one settings place


def test_the_terminal_reads_its_interactive_limits_from_quotas():
    # Arrange
    from apps.workspace.console_app.views.terminal import config
    from config.settings.quotas import SLURM_QUOTAS

    # Act
    observed = (
        config.SLURM_PARTITION,
        config.SLURM_TIME_LIMIT,
        config.SLURM_CPUS,
        config.SLURM_MEMORY_GB,
    )
    # Assert
    assert observed == (
        SLURM_QUOTAS["interactive_partition"],
        SLURM_QUOTAS["interactive_time_limit"],
        int(SLURM_QUOTAS["interactive_cpus"]),
        int(SLURM_QUOTAS["interactive_memory_gb"]),
    )
