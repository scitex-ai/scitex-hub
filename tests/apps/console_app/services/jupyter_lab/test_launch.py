"""Launching a project JupyterLab as a SLURM job (real DB, fake SLURM on PATH)."""

from __future__ import annotations

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from apps.workspace.console_app.models import (
    ComputeIdentity,
    ProjectService,
    WorkloadSession,
)
from apps.workspace.console_app.services.project_service_manager import (
    ProjectServiceManager,
)

from .conftest import BIND_IP, NODE, jupyter_settings, make_service

pytestmark = pytest.mark.django_db

PORT_MIN = 18800
PORT_MAX = 18809


@pytest.fixture
def launch(settings, fake_slurm):
    jupyter_settings(settings, [PORT_MIN, PORT_MAX])
    fake_slurm.set(FAKE_SLURM_JOB_ID="7001")
    return fake_slurm


def _start(user, project, *, as_root=True, service_type="jupyter"):
    return ProjectServiceManager(as_root=as_root).start_service(
        user, project, service_type
    )


def _argv(fake):
    return fake.calls("sbatch")[0]["argv"]


def _script(fake):
    return fake.calls("sbatch")[0]["stdin"]


def _refused(user, project, **kw):
    try:
        _start(user, project, **kw)
    except (ValidationError, PermissionDenied):
        return True
    return False


# -- sbatch command line ------------------------------------------------------


def test_sbatch_is_pinned_to_the_configured_node(launch, owner, project):
    # Arrange
    # Act
    _start(owner, project)
    # Assert
    assert f"--nodelist={NODE}" in _argv(launch)


def test_sbatch_is_parsable_so_the_job_id_is_read(launch, owner, project):
    # Arrange
    # Act
    _start(owner, project)
    # Assert
    assert "--parsable" in _argv(launch)


def test_root_broker_submits_as_the_users_compute_uid(launch, owner, project):
    # Arrange
    # Act
    _start(owner, project, as_root=True)
    # Assert
    uid = ComputeIdentity.objects.get(user=owner).uid
    assert f"--uid={uid}" in _argv(launch)


def test_root_broker_submits_with_the_users_compute_gid(launch, owner, project):
    # Arrange
    # Act
    _start(owner, project, as_root=True)
    # Assert
    gid = ComputeIdentity.objects.get(user=owner).gid
    assert f"--gid={gid}" in _argv(launch)


def test_non_root_broker_does_not_pass_uid(launch, owner, project):
    # Arrange
    # Act
    _start(owner, project, as_root=False)
    # Assert
    assert not any(a.startswith("--uid=") for a in _argv(launch))


def test_sbatch_uses_the_configured_partition(launch, owner, project):
    # Arrange
    # Act
    _start(owner, project)
    # Assert
    assert "--partition=express" in _argv(launch)


def test_sbatch_runs_in_the_project_directory(launch, owner, project):
    # Arrange
    # Act
    _start(owner, project)
    # Assert
    assert any(
        a.startswith("--chdir=") and a.endswith("/alice/proj/eeg")
        for a in _argv(launch)
    )


def test_token_is_never_in_sbatch_argv(launch, owner, project):
    # Arrange
    # Act
    service = _start(owner, project)
    # Assert
    assert service.config["token"] not in " ".join(_argv(launch))


# -- batch script -------------------------------------------------------------


def test_token_reaches_jupyter_through_an_env_var_in_the_script(launch, owner, project):
    # Arrange
    # Act
    service = _start(owner, project)
    # Assert
    assert f"export JUPYTER_TOKEN={service.config['token']}" in _script(launch)


def test_script_binds_jupyter_to_the_configured_bind_ip(launch, owner, project):
    # Arrange
    # Act
    _start(owner, project)
    # Assert
    assert f"--ip={BIND_IP}" in _script(launch)


def test_script_never_binds_jupyter_to_all_interfaces(launch, owner, project):
    # Arrange
    # Act
    _start(owner, project)
    # Assert
    assert "0.0.0.0" not in _script(launch)


def test_script_preflights_jupyterlab_and_the_code_formatter(launch, owner, project):
    # Arrange
    # Act
    _start(owner, project)
    # Assert
    assert "import jupyterlab, jupyterlab_code_formatter" in _script(launch)


def test_script_preflights_ruff(launch, owner, project):
    # Arrange
    # Act
    _start(owner, project)
    # Assert
    assert "-m ruff --version" in _script(launch)


def test_script_serves_under_the_project_base_url(launch, owner, project):
    # Arrange
    # Act
    _start(owner, project)
    # Assert
    assert "--ServerApp.base_url=/alice/eeg/jupyter/" in _script(launch)


def test_script_gives_the_job_a_private_home_next_to_its_log(launch, owner, project):
    # Arrange
    # Act
    service = _start(owner, project)
    # Assert
    home = service.config["log_path"].rsplit("/", 1)[0] + "/home"
    assert f"export HOME={home}" in _script(launch)


def test_script_never_leaves_the_hubs_root_home_to_the_job(launch, owner, project):
    # Arrange
    # Act
    _start(owner, project)
    # Assert
    assert "export HOME=/root" not in _script(launch)


def test_script_refuses_to_move_to_another_port(launch, owner, project):
    # Arrange
    # Act
    _start(owner, project)
    # Assert
    assert "--ServerApp.port_retries=0" in _script(launch)


# -- the row ------------------------------------------------------------------


def test_a_new_service_starts_as_starting_not_running(launch, owner, project):
    # Arrange
    # Act
    service = _start(owner, project)
    # Assert
    assert service.status == "starting"


def test_the_row_records_the_slurm_job_id(launch, owner, project):
    # Arrange
    # Act
    service = _start(owner, project)
    # Assert
    assert ProjectService.objects.get(pk=service.pk).config["slurm_job_id"] == "7001"


def test_the_token_is_long_and_random(launch, owner, project):
    # Arrange
    # Act
    service = _start(owner, project)
    # Assert
    assert len(service.config["token"]) >= 43


def test_the_workload_row_is_bound_to_the_slurm_job(launch, owner, project):
    # Arrange
    # Act
    _start(owner, project)
    # Assert
    assert WorkloadSession.objects.filter(
        workload=WorkloadSession.WORKLOAD_SERVICE,
        scheduler=WorkloadSession.SCHEDULER_SLURM,
        scheduler_job_id="7001",
    ).exists()


def test_port_is_chosen_within_the_range(launch, owner, project):
    # Arrange
    # Act
    service = _start(owner, project)
    # Assert
    assert PORT_MIN <= service.port <= PORT_MAX


def test_port_skips_one_in_use_on_the_same_node(launch, owner, project, other_project):
    # Arrange
    make_service(other_project, PORT_MIN)
    # Act
    service = _start(owner, project)
    # Assert
    assert service.port == PORT_MIN + 1


def test_starting_again_returns_the_active_service(launch, owner, project):
    # Arrange
    first = _start(owner, project)
    # Act
    second = _start(owner, project)
    # Assert
    assert second.service_id == first.service_id


def test_starting_again_does_not_submit_a_second_job(launch, owner, project):
    # Arrange
    _start(owner, project)
    # Act
    _start(owner, project)
    # Assert
    assert len(launch.calls("sbatch")) == 1


def test_member_may_not_start_while_owner_only_is_on_by_default(
    launch, member, project
):
    # Arrange
    # Act
    # Assert
    with pytest.raises(PermissionDenied):
        _start(member, project)


def test_member_may_start_when_owner_only_is_off(settings, launch, member, project):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_OWNER_ONLY = False
    # Act
    service = _start(member, project)
    # Assert
    assert service.status == "starting"


# -- refusals -----------------------------------------------------------------


def test_stranger_may_not_start(launch, stranger, project):
    # Arrange
    # Act
    # Assert
    with pytest.raises(PermissionDenied):
        _start(stranger, project)


@pytest.mark.parametrize("service_type", ["tensorboard", "mlflow", "streamlit"])
def test_retired_service_types_are_refused(launch, owner, project, service_type):
    # Arrange
    # Act
    # Assert
    with pytest.raises(ValidationError, match="not available"):
        _start(owner, project, service_type=service_type)


@pytest.mark.parametrize("service_type", ["tensorboard", "mlflow", "streamlit"])
def test_retired_service_types_submit_nothing(launch, owner, project, service_type):
    # Arrange
    _refused(owner, project, service_type=service_type)
    # Act
    calls = launch.calls("sbatch")
    # Assert
    assert calls == []


@pytest.mark.parametrize(
    "name, value",
    [
        ("NODE", ""),
        ("PYTHON", ""),
        ("BIND_IP", ""),
        ("BIND_IP", "0.0.0.0"),
        ("BIND_IP", "::"),
        ("BIND_IP", "not-an-ip"),
        ("BIND_IP", "224.0.0.1"),
        ("PYTHON", "python3"),
    ],
)
def test_missing_or_unsafe_setting_is_refused_naming_it(
    launch, settings, owner, project, name, value
):
    # Arrange
    setattr(settings, f"SCITEX_HUB_JUPYTER_{name}", value)
    # Act
    # Assert
    with pytest.raises(ValidationError, match=f"SCITEX_HUB_JUPYTER_{name}"):
        _start(owner, project)


@pytest.mark.parametrize(
    "name, value",
    [
        ("NODE", ""),
        ("PYTHON", ""),
        ("BIND_IP", ""),
        ("BIND_IP", "0.0.0.0"),
        ("BIND_IP", "::"),
    ],
)
def test_missing_or_unsafe_setting_submits_nothing(
    launch, settings, owner, project, name, value
):
    # Arrange
    setattr(settings, f"SCITEX_HUB_JUPYTER_{name}", value)
    _refused(owner, project)
    # Act
    calls = launch.calls("sbatch")
    # Assert
    assert calls == []


def test_missing_setting_leaves_no_row(launch, settings, owner, project):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_NODE = ""
    # Act
    _refused(owner, project)
    # Assert
    assert not ProjectService.objects.filter(project=project).exists()


def test_total_capacity_is_refused(launch, settings, owner, project, other_project):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_MAX_TOTAL = 1
    make_service(other_project, PORT_MIN)
    # Act
    # Assert
    with pytest.raises(ValidationError, match="capacity reached"):
        _start(owner, project)


def test_total_capacity_submits_nothing(
    launch, settings, owner, project, other_project
):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_MAX_TOTAL = 1
    make_service(other_project, PORT_MIN)
    _refused(owner, project)
    # Act
    calls = launch.calls("sbatch")
    # Assert
    assert calls == []


def test_per_project_limit_is_refused(launch, settings, owner, project):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_MAX_PER_PROJECT = 0
    # Act
    # Assert
    with pytest.raises(ValidationError, match="per project"):
        _start(owner, project)


def test_per_project_limit_submits_nothing(launch, settings, owner, project):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_MAX_PER_PROJECT = 0
    _refused(owner, project)
    # Act
    calls = launch.calls("sbatch")
    # Assert
    assert calls == []


def test_no_free_port_is_refused(launch, settings, owner, project, other_project):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_PORT_MAX = PORT_MIN
    make_service(other_project, PORT_MIN)
    # Act
    # Assert
    with pytest.raises(ValidationError, match="no free port"):
        _start(owner, project)


def test_sbatch_failure_is_refused(launch, owner, project):
    # Arrange
    launch.set(FAKE_SBATCH_FAIL="1")
    # Act
    # Assert
    with pytest.raises(ValidationError, match="could not be submitted"):
        _start(owner, project)


def test_sbatch_failure_leaves_no_service_row(launch, owner, project):
    # Arrange
    launch.set(FAKE_SBATCH_FAIL="1")
    # Act
    _refused(owner, project)
    # Assert
    assert not ProjectService.objects.filter(project=project).exists()


def test_sbatch_failure_leaves_no_workload_row(launch, owner, project):
    # Arrange
    launch.set(FAKE_SBATCH_FAIL="1")
    # Act
    _refused(owner, project)
    # Assert
    assert not WorkloadSession.objects.filter(user=owner).exists()
