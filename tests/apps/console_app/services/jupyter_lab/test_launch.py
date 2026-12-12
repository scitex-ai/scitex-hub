"""Starting a project JupyterLab fails closed (real DB, fake SLURM on PATH).

The launcher that ran JupyterLab as the hub's own uid is removed. Until the
isolated launcher (per-user uid, host Apptainer, privileged helper) is
installed, every start is refused with nothing submitted and nothing written.
"""

from __future__ import annotations

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from apps.workspace.console_app.models import (
    ComputeIdentity,
    ProjectService,
    WorkloadSession,
)
from apps.workspace.console_app.services.jupyter_lab._isolation import (
    JupyterNotIsolated,
)
from apps.workspace.console_app.services.project_service_manager import (
    ProjectServiceManager,
)

from .conftest import jupyter_settings, make_service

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


def _refused(user, project, **kw):
    try:
        _start(user, project, **kw)
    except (ValidationError, PermissionDenied):
        return True
    return False


# -- fail closed: no isolated launcher ----------------------------------------


@pytest.mark.parametrize("as_root", [True, False])
def test_owner_start_is_refused_until_the_isolated_launcher_exists(
    launch, owner, project, as_root
):
    # Arrange
    # Act
    # Assert
    with pytest.raises(JupyterNotIsolated, match="JupyterLab is disabled"):
        _start(owner, project, as_root=as_root)


@pytest.mark.parametrize("as_root", [True, False])
def test_refused_start_submits_nothing_to_slurm(launch, owner, project, as_root):
    # Arrange
    _refused(owner, project, as_root=as_root)
    # Act
    calls = launch.calls("sbatch")
    # Assert
    assert calls == []


def test_refused_start_leaves_no_service_row(launch, owner, project):
    # Arrange
    # Act
    _refused(owner, project)
    # Assert
    assert not ProjectService.objects.filter(project=project).exists()


def test_refused_start_leaves_no_workload_row(launch, owner, project):
    # Arrange
    # Act
    _refused(owner, project)
    # Assert
    assert not WorkloadSession.objects.filter(user=owner).exists()


def test_refused_start_allocates_no_compute_uid(launch, owner, project):
    # Arrange
    # Act
    _refused(owner, project)
    # Assert
    assert not ComputeIdentity.objects.filter(user=owner).exists()


def test_member_is_refused_too_when_owner_only_is_off(
    settings, launch, member, project
):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_OWNER_ONLY = False
    # Act
    # Assert
    with pytest.raises(JupyterNotIsolated):
        _start(member, project)


def test_an_active_row_of_the_removed_launcher_is_not_handed_back(
    launch, owner, project
):
    # Arrange: a running row without the isolation marker (old launcher).
    make_service(project, PORT_MIN, isolation=None)
    # Act
    # Assert
    with pytest.raises(JupyterNotIsolated):
        _start(owner, project)


# -- access -------------------------------------------------------------------


def test_member_may_not_start_while_owner_only_is_on_by_default(
    launch, member, project
):
    # Arrange
    # Act
    # Assert
    with pytest.raises(PermissionDenied):
        _start(member, project)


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


# -- settings -----------------------------------------------------------------


@pytest.mark.parametrize(
    "name, value",
    [
        ("NODE", ""),
        ("BIND_IP", ""),
        ("BIND_IP", "0.0.0.0"),
        ("BIND_IP", "::"),
        ("BIND_IP", "not-an-ip"),
        ("BIND_IP", "224.0.0.1"),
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


def test_legacy_python_setting_is_refused_naming_it(launch, settings, owner, project):
    # Arrange: a stale .env from the removed launcher.
    settings.SCITEX_HUB_JUPYTER_PYTHON = "/opt/scitex/envs/test/venv/bin/python"
    # Act
    # Assert
    with pytest.raises(ValidationError, match="SCITEX_HUB_JUPYTER_PYTHON.*removed"):
        _start(owner, project)


def test_legacy_python_setting_submits_nothing(launch, settings, owner, project):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_PYTHON = "/opt/scitex/envs/test/venv/bin/python"
    _refused(owner, project)
    # Act
    calls = launch.calls("sbatch")
    # Assert
    assert calls == []
