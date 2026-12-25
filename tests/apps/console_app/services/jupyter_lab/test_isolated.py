"""The isolated launcher (design 5.1-5.3) against the REAL helper process on a temp socket.

What a non-root test can prove with the real helper: every configuration
guard, the real effects of ensure_identity/ensure_project (scratch accounts,
labelled project dir), helper refusals, and that a failed submit leaves
nothing behind. A successful submit needs root (chown to the job uid). The
start, status, stop and membership-hook paths are proven end to end against
the installed root helper on the dev host (see the PR description).
"""

from __future__ import annotations

import stat

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from apps.workspace.console_app.models import ProjectService, WorkloadSession
from apps.workspace.console_app.services.jupyter_lab._isolated import (
    project_gid,
    session_mode,
)
from apps.workspace.console_app.services.project_service_manager import (
    ProjectServiceManager,
)

from .conftest import jupyter_settings
from .real_helper import MY_GID, RealHelper

pytestmark = pytest.mark.django_db
NB = "scitex-nb-test.net"


@pytest.fixture
def helper():
    real = RealHelper()
    yield real
    real.stop()


@pytest.fixture
def isolated(settings, fake_slurm, helper, project):
    jupyter_settings(settings, [18800, 18809], SCITEX_HUB_JUPYTER_MAX_PER_PROJECT=3)
    settings.SCITEX_HUB_JUPYTER_HELPER_SOCKET = helper.socket_path
    settings.SCITEX_HUB_JUPYTER_NB_DOMAIN = NB
    settings.SCITEX_HUB_JUPYTER_HANDOFF_KEY = "k" * 40
    settings.SCITEX_HUB_JUPYTER_OWNER_ONLY = False
    # The project gid must be a group this non-root test belongs to.
    settings.SCITEX_HUB_PROJECT_GID_BASE = MY_GID - project.pk
    helper.host.make_project("alice", "eeg")
    return helper


def _start(user, project):
    return ProjectServiceManager().start_service(user, project, "jupyter")


def _refusal(user, project) -> str:
    with pytest.raises((ValidationError, PermissionDenied)) as info:
        _start(user, project)
    return str(info.value)


# -- configuration guards (fail closed) -------------------------------------------


@pytest.mark.parametrize(
    "name, value, expected",
    [
        ("SCITEX_HUB_JUPYTER_NB_DOMAIN", "", "NB_DOMAIN"),
        ("SCITEX_HUB_JUPYTER_NB_DOMAIN", "not a domain", "valid domain"),
        ("SCITEX_HUB_JUPYTER_HELPER_SOCKET", "", "HELPER_SOCKET"),
        ("SCITEX_HUB_JUPYTER_HANDOFF_KEY", "short", "HANDOFF_KEY"),
        ("SCITEX_HUB_JUPYTER_HELPER_SOCKET", "/no/such/helper.sock", "not available"),
    ],
)
def test_bad_launcher_configuration_refuses(
    settings, isolated, owner, project, name, value, expected
):
    # Arrange
    setattr(settings, name, value)
    # Act
    message = _refusal(owner, project)
    # Assert
    assert expected in message


def test_bad_launcher_configuration_writes_nothing(settings, isolated, owner, project):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_NB_DOMAIN = ""
    # Act
    _refusal(owner, project)
    # Assert
    assert not ProjectService.objects.exists()


@pytest.mark.parametrize("hub_host", [NB, "app." + NB])
def test_a_notebook_domain_equal_to_or_above_a_hub_host_is_refused(
    settings, isolated, owner, project, hub_host
):
    # Arrange: hub cookies would reach the notebook site.
    settings.ALLOWED_HOSTS = ["testserver", hub_host]
    # Act
    message = _refusal(owner, project)
    # Assert
    assert "must not be the hub's host" in message


def test_a_session_cookie_domain_covering_the_notebook_site_is_refused(
    settings, isolated, owner, project
):
    # Arrange
    settings.SESSION_COOKIE_DOMAIN = "." + NB
    # Act
    message = _refusal(owner, project)
    # Assert
    assert "must not be the hub's host" in message


def test_a_tampered_image_makes_the_real_helper_report_unverified(
    isolated, owner, project
):
    # Arrange
    isolated.host.sif.write_bytes(b"TAMPERED")
    # Act
    message = _refusal(owner, project)
    # Assert
    assert "checksum" in message


def test_a_tampered_image_sends_nothing_but_health(isolated, owner, project):
    # Arrange
    isolated.host.sif.write_bytes(b"TAMPERED")
    # Act
    _refusal(owner, project)
    # Assert
    assert set(isolated.audit_verbs()) == {"health"}


def test_a_stranger_cannot_start(isolated, stranger, project):
    # Arrange
    # Act
    # Assert
    with pytest.raises(PermissionDenied):
        _start(stranger, project)


# -- real helper effects before submit ---------------------------------------------


def test_start_creates_the_users_compute_account_through_the_helper(
    isolated, owner, project
):
    # Arrange
    _refusal(owner, project)  # submit needs root; everything before it is real
    # Act
    passwd = (isolated.host.etc / "passwd").read_text()
    # Assert
    assert "scitex-u20000:x:20000:20000:" in passwd


def test_start_labels_the_project_dir_with_its_group(isolated, owner, project):
    # Arrange
    _refusal(owner, project)
    # Act
    mode = (isolated.host.data / "alice/proj/eeg").stat()
    # Assert
    assert (stat.S_IMODE(mode.st_mode), mode.st_gid) == (0o2770, project_gid(project))


def test_start_asks_the_helper_in_order(isolated, owner, project):
    # Arrange
    _refusal(owner, project)
    # Act
    verbs = [v for v in isolated.audit_verbs() if v != "health"]
    # Assert
    assert verbs == ["ensure_identity", "ensure_project", "submit"]


def test_a_failed_submit_leaves_no_service_row(isolated, owner, project):
    # Arrange
    # Act
    _refusal(owner, project)
    # Assert
    assert not ProjectService.objects.exists()


def test_a_failed_submit_leaves_no_workload_row(isolated, owner, project):
    # Arrange
    # Act
    _refusal(owner, project)
    # Assert
    assert not WorkloadSession.objects.exists()


def test_a_uid_taken_on_the_host_is_refused_by_the_real_helper(
    isolated, owner, project
):
    # Arrange: uid 20000 already belongs to an unrelated account on the host.
    isolated.host.add_passwd("intruder:x:20000:20000::/home/intruder:/bin/bash")
    # Act
    message = _refusal(owner, project)
    # Assert
    assert "uid_taken" in message


def test_a_missing_project_dir_is_refused_by_the_real_helper(isolated, owner, project):
    # Arrange
    (isolated.host.data / "alice/proj/eeg").rmdir()
    # Act
    message = _refusal(owner, project)
    # Assert
    assert "bad_project_path" in message


# -- pure decisions ------------------------------------------------------------------


@pytest.mark.parametrize(
    "level, role, mode",
    [("read", "collaborator", "ro"), ("write", "collaborator", "rw"),
     ("admin", "collaborator", "rw"), ("read", "admin", "rw")],
)  # fmt: skip
def test_members_get_a_mode_from_their_permission(member, project, level, role, mode):
    # Arrange
    project.memberships.filter(user=member).update(permission_level=level, role=role)
    # Act
    result = session_mode(member, project)
    # Assert
    assert result == mode


def test_the_owner_gets_read_write(owner, project):
    # Arrange
    # Act
    result = session_mode(owner, project)
    # Assert
    assert result == "rw"


def test_the_project_gid_is_the_base_plus_the_primary_key(settings, project):
    # Arrange
    settings.SCITEX_HUB_PROJECT_GID_BASE = 1_000_000
    # Act
    gid = project_gid(project)
    # Assert
    assert gid == 1_000_000 + project.pk
