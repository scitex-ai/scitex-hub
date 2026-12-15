"""Light compute jobs (scitex-hpc's port) against the REAL helper on a temp socket.

As for JupyterLab (test_isolated.py), a non-root test proves every guard and
refusal and that a failed submit leaves nothing; the successful start (which
needs root to chown the session dir to the job uid) is proven against the
installed root helper on the dev host (see the PR).
"""

from __future__ import annotations

import os
import uuid
from datetime import timedelta
from functools import partial
from types import SimpleNamespace

import pytest
from django.utils import timezone
from scitex_hpc.compute_port import InvalidJob, RunnerUnavailable
from scitex_sdk.host import ProjectAccess

from apps.workspace.console_app.models import WorkloadSession
from apps.workspace.console_app.services.light_jobs import (
    LABEL,
    MAX_REFRESH_PER_PAGE,
    HubLightJobRunner,
    read_log_tail,
)

from .real_helper import MY_GID, RealHelper

pytestmark = pytest.mark.django_db


@pytest.fixture
def helper():
    real = RealHelper()
    yield real
    real.stop()


@pytest.fixture
def enabled(settings, helper, project):
    settings.SCITEX_HUB_JUPYTER_HELPER_SOCKET = helper.socket_path
    settings.SCITEX_HUB_LIGHT_JOBS_ENABLED = "true"
    settings.SCITEX_HUB_PROJECT_GID_BASE = MY_GID - project.pk
    helper.host.make_project("alice", "eeg")
    return helper


def _caller(user):
    return SimpleNamespace(user=user, token_id="tok-1", scopes=(), project=None)


def _access(tmp_path):
    return ProjectAccess("alice/eeg", "EEG", tmp_path)


def _submit(user, tmp_path, **overrides):
    params = {
        "code": "print('hello')",
        "cpus": 1,
        "memory_gb": 1,
        "time_limit_minutes": 5,
        "project_access": "ro",
    }
    params.update(overrides)
    return HubLightJobRunner().submit(
        caller=_caller(user), project=_access(tmp_path), request=None, **params
    )


def _job_row(user, project, *, job_id=None, age=None, **tags):
    from apps.workspace.console_app.services.slurm.tags import SlurmTags
    from apps.workspace.console_app.services.workload_sessions import (
        begin_workload,
        bind_job,
    )

    row = begin_workload(
        user_id=user.pk,
        tags=SlurmTags.for_project(project.pk),
        workload=WorkloadSession.WORKLOAD_JOB,
        extra_tags={"scitex.job_state": "queued", **tags},
        max_seconds=300,
        label=LABEL,
    )
    if job_id is not None:
        bind_job(row, job_id)
    if age is not None:
        row.started_at = timezone.now() - age
        row.save(update_fields=["started_at"])
    return row


def _get(user, row, tmp_path):
    return HubLightJobRunner().get(
        caller=_caller(user), project=_access(tmp_path), job_id=str(row.session_id)
    )


# -- fail closed ----------------------------------------------------------------


def test_disabled_runner_refuses(settings, enabled, owner, tmp_path):
    # Arrange
    settings.SCITEX_HUB_LIGHT_JOBS_ENABLED = ""
    # Act
    attempt = partial(_submit, owner, tmp_path)
    # Assert
    with pytest.raises(RunnerUnavailable):
        attempt()


def test_missing_helper_socket_refuses(settings, enabled, owner, tmp_path):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_HELPER_SOCKET = ""
    # Act
    attempt = partial(_submit, owner, tmp_path)
    # Assert
    with pytest.raises(RunnerUnavailable):
        attempt()


def test_unreachable_helper_refuses(settings, enabled, owner, tmp_path):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_HELPER_SOCKET = "/no/such/helper.sock"
    # Act
    attempt = partial(_submit, owner, tmp_path)
    # Assert
    with pytest.raises(RunnerUnavailable):
        attempt()


# -- limits and permissions -------------------------------------------------------


@pytest.mark.parametrize(
    "overrides",
    [{"cpus": 3}, {"memory_gb": 5}, {"time_limit_minutes": 31}, {"cpus": 0}],
)
def test_over_cap_requests_are_refused(enabled, owner, tmp_path, overrides):
    # Arrange
    # Act
    attempt = partial(_submit, owner, tmp_path, **overrides)
    # Assert
    with pytest.raises(InvalidJob):
        attempt()


def test_a_read_member_cannot_write_the_project(enabled, member, tmp_path):
    # Arrange
    # Act
    attempt = partial(_submit, member, tmp_path, project_access="rw")
    # Assert
    with pytest.raises(InvalidJob):
        attempt()


def test_a_stranger_cannot_submit(enabled, stranger, tmp_path):
    # Arrange
    # Act
    attempt = partial(_submit, stranger, tmp_path)
    # Assert
    with pytest.raises(InvalidJob):
        attempt()


def test_a_refused_submit_leaves_no_row(enabled, owner, tmp_path):
    # Arrange: without root the helper stops at chowning the session dir.
    refused = (RunnerUnavailable, InvalidJob)
    # Act
    try:
        _submit(owner, tmp_path)
    except refused:
        pass
    # Assert
    assert not WorkloadSession.objects.filter(label=LABEL).exists()


def test_a_light_job_is_not_refused_by_the_partition_allow_list(
    enabled, owner, tmp_path
):
    # Arrange: the helper picks the partition; the user chose none. Without
    # root the helper then fails at chowning the session dir (503).
    # Act
    attempt = partial(_submit, owner, tmp_path)
    # Assert
    with pytest.raises(RunnerUnavailable):
        attempt()


@pytest.mark.parametrize("code", ["", "a\0b"])
def test_code_the_helper_refuses_is_an_invalid_job(enabled, owner, tmp_path, code):
    # Arrange: the helper answers bad_field for empty code or a NUL byte.
    # Act
    attempt = partial(_submit, owner, tmp_path, code=code)
    # Assert
    with pytest.raises(InvalidJob):
        attempt()


def test_code_the_helper_refuses_leaves_no_row(enabled, owner, tmp_path):
    # Arrange
    # Act
    try:
        _submit(owner, tmp_path, code="")
    except InvalidJob:
        pass
    # Assert
    assert not WorkloadSession.objects.filter(label=LABEL).exists()


# -- reading jobs -----------------------------------------------------------------


def test_owner_sees_their_job(enabled, owner, project, tmp_path):
    # Arrange
    row = _job_row(owner, project)
    # Act
    job = HubLightJobRunner().get(
        caller=_caller(owner), project=_access(tmp_path), job_id=str(row.session_id)
    )
    # Assert
    assert (job["id"], job["status"], job["network"]) == (
        str(row.session_id),
        "queued",
        "none",
    )


def test_another_user_cannot_see_the_job(enabled, owner, member, project, tmp_path):
    # Arrange
    row = _job_row(owner, project)
    # Act
    job = HubLightJobRunner().get(
        caller=_caller(member), project=_access(tmp_path), job_id=str(row.session_id)
    )
    # Assert
    assert job is None


def test_a_malformed_job_id_is_not_found(enabled, owner, tmp_path):
    # Arrange
    # Act
    job = HubLightJobRunner().get(
        caller=_caller(owner), project=_access(tmp_path), job_id="../../etc"
    )
    # Assert
    assert job is None


# -- status refresh -----------------------------------------------------------------


def test_a_status_refresh_never_asks_for_health(enabled, owner, project, tmp_path):
    # Arrange
    row = _job_row(owner, project, job_id="4242")
    # Act
    _get(owner, row, tmp_path)
    # Assert
    assert enabled.audit_verbs() == ["job_status"]


def test_a_job_the_helper_does_not_know_is_finished_as_lost(
    enabled, owner, project, tmp_path
):
    # Arrange: the helper answers unknown_session.
    row = _job_row(owner, project, job_id="4242")
    # Act
    job = _get(owner, row, tmp_path)
    row.refresh_from_db()
    # Assert
    assert (job["status"], row.stop_reason) == (
        "failed",
        WorkloadSession.StopReason.LOST,
    )


def test_an_overdue_row_without_a_job_is_finished_as_lost(
    enabled, owner, project, tmp_path
):
    # Arrange: time limit 5 min, started 16 min ago, never bound to a job.
    row = _job_row(owner, project, age=timedelta(minutes=16))
    # Act
    _get(owner, row, tmp_path)
    row.refresh_from_db()
    # Assert
    assert row.stop_reason == WorkloadSession.StopReason.LOST


def test_an_overdue_row_is_lost_when_the_helper_is_unreachable(
    settings, enabled, owner, project, tmp_path
):
    # Arrange
    row = _job_row(owner, project, job_id="4242", age=timedelta(minutes=16))
    settings.SCITEX_HUB_JUPYTER_HELPER_SOCKET = "/no/such/helper.sock"
    # Act
    job = _get(owner, row, tmp_path)
    # Assert
    assert job["status"] == "failed"


def test_a_recent_row_stays_queued_when_the_helper_is_unreachable(
    settings, enabled, owner, project, tmp_path
):
    # Arrange
    row = _job_row(owner, project, job_id="4242")
    settings.SCITEX_HUB_JUPYTER_HELPER_SOCKET = "/no/such/helper.sock"
    # Act
    job = _get(owner, row, tmp_path)
    # Assert
    assert job["status"] == "queued"


def test_a_list_page_refreshes_at_most_20_active_rows(
    enabled, owner, project, tmp_path
):
    # Arrange
    for _ in range(MAX_REFRESH_PER_PAGE + 5):
        _job_row(owner, project, job_id="4242")
    # Act
    HubLightJobRunner().list(
        caller=_caller(owner), project=_access(tmp_path), offset=0, limit=50
    )
    # Assert
    assert enabled.audit_verbs().count("job_status") == MAX_REFRESH_PER_PAGE


def test_list_pages_the_callers_jobs(enabled, owner, project, tmp_path):
    # Arrange
    for _ in range(3):
        _job_row(owner, project)
    # Act
    items, more = HubLightJobRunner().list(
        caller=_caller(owner), project=_access(tmp_path), offset=0, limit=2
    )
    # Assert
    assert (len(items), more) == (2, True)


# -- logs ---------------------------------------------------------------------------


def test_log_tail_returns_the_end(tmp_path):
    # Arrange
    sid = str(uuid.uuid4())
    (tmp_path / sid).mkdir()
    (tmp_path / sid / "log").write_text("a" * 10 + "END")
    # Act
    tail = read_log_tail(tmp_path, sid, 3)
    # Assert
    assert (tail["text"], tail["truncated"], tail["size"]) == ("END", True, 13)


def test_a_linked_log_is_refused(tmp_path):
    # Arrange
    sid = str(uuid.uuid4())
    (tmp_path / sid).mkdir()
    secret = tmp_path / "secret"
    secret.write_text("not yours")
    os.symlink(secret, tmp_path / sid / "log")
    # Act
    attempt = partial(read_log_tail, tmp_path, sid, 100)
    # Assert
    with pytest.raises(InvalidJob):
        attempt()


def test_a_hard_linked_log_is_refused(tmp_path):
    # Arrange: a second link to the log (e.g. to a file the job uid can read).
    sid = str(uuid.uuid4())
    (tmp_path / sid).mkdir()
    secret = tmp_path / "secret"
    secret.write_text("not yours")
    os.link(secret, tmp_path / sid / "log")
    # Act
    attempt = partial(read_log_tail, tmp_path, sid, 100)
    # Assert
    with pytest.raises(InvalidJob):
        attempt()


def test_a_linked_session_dir_is_refused(tmp_path):
    # Arrange
    sid = str(uuid.uuid4())
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "log").write_text("not yours")
    os.symlink(elsewhere, tmp_path / sid)
    # Act
    attempt = partial(read_log_tail, tmp_path, sid, 100)
    # Assert
    with pytest.raises(InvalidJob):
        attempt()


def test_a_non_uuid_session_is_refused(tmp_path):
    # Arrange
    # Act
    attempt = partial(read_log_tail, tmp_path, "../x", 100)
    # Assert
    with pytest.raises(ValueError):
        attempt()


# -- deployment check -----------------------------------------------------------------


@pytest.fixture
def placeholder_env():
    name = "SCITEX_HUB_SLURM_CONTAINER_PATH"
    saved = os.environ.get(name)
    os.environ[name] = "/path/to/singularity/current-sandbox"
    yield
    if saved is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = saved


def test_placeholder_compute_path_fails_the_deploy_check(placeholder_env):
    # Arrange
    from apps.workspace.console_app.checks import compute_paths_are_real

    # Act
    errors = compute_paths_are_real()
    # Assert
    assert [e.id for e in errors] == ["console_app.E001"]


# -- metering -------------------------------------------------------------------------


def test_a_finished_job_is_debited_once_to_its_key(owner, project):
    # Arrange
    from apps.infra.spend_app.credit_models import CreditEntry
    from apps.workspace.console_app.services.light_jobs import meter_job

    row = _job_row(owner, project, **{"scitex.token": "tok-1", "scitex.elapsed_s": 60})
    # Act
    HubLightJobRunner._finish(row, "succeeded", {})
    meter_job(row)
    # Assert
    assert list(
        CreditEntry.objects.filter(operation_id="compute.jobs.create").values_list(
            "token_id", "usage_kind"
        )
    ) == [("tok-1", "light_job")]
