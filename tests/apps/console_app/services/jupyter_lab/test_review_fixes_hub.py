"""Fixes from the independent review (2026-12-04), hub side: H1 (probe), H2, M1, M5.

The helper is the REAL helper process (real_helper.py). A non-root test cannot
submit a job, so cancels reach the real helper as `unknown_session`, which the
hub treats as confirmed (nothing left to cancel).
"""

from __future__ import annotations

import logging
import os
import socket
import tempfile
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction

from apps.infra.project_app.models import ProjectMembership
from apps.workspace.console_app.models import ProjectService
from apps.workspace.console_app.services.jupyter_lab import _isolated
from apps.workspace.console_app.services.jupyter_lab._isolation import ISOLATION_MARKER
from apps.workspace.console_app.services.jupyter_lab._status import (
    refresh_status,
    stop_service,
)
from apps.workspace.console_app.services.project_service_manager import (
    ProjectServiceManager,
)

from .conftest import jupyter_settings
from .real_helper import RealHelper

pytestmark = pytest.mark.django_db
ME = os.getuid()


@pytest.fixture
def helper():
    real = RealHelper()
    yield real
    real.stop()


@pytest.fixture
def configured(settings, fake_slurm, helper):
    jupyter_settings(settings, [18800, 18809])
    settings.SCITEX_HUB_JUPYTER_HELPER_SOCKET = helper.socket_path
    settings.SCITEX_HUB_JUPYTER_NB_DOMAIN = "scitex-nb-test.net"
    settings.SCITEX_HUB_JUPYTER_HANDOFF_KEY = "k" * 40
    settings.SCITEX_HUB_JUPYTER_OWNER_ONLY = False
    return helper


def _row(project, user, **config):
    values = {"isolation": ISOLATION_MARKER, "uid": 20001, "token": "t" * 43,
              "slurm_job_id": "4242", "origin_label": "a" * 26}  # fmt: skip
    values.update(config)
    return ProjectService.objects.create(
        project=project, user=user, service_type="jupyter", port=18800, status="running",
        config=values,
    )  # fmt: skip


def _cancelled_sids(helper) -> list[str]:
    import json

    path = helper.host.state_dir / "audit.log"
    rows = (
        [json.loads(ln) for ln in path.read_text().splitlines()]
        if path.exists()
        else []
    )
    return [r["request"]["service_id"] for r in rows if r.get("verb") == "cancel"]


# -- H1: the status probe never follows a planted symlink ---------------------------


def _socket_pair_dir():
    root = Path(tempfile.mkdtemp(prefix="h1", dir="/tmp"))
    target = root / "target.sock"
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(str(target))
    srv.listen(1)
    (root / "run").mkdir()
    return root, target, srv


def test_the_safe_opener_refuses_a_symlink_to_another_socket():
    # Arrange
    from apps.workspace.console_app.services.jupyter_lab._safe_socket import (
        UnsafeSocket,
        open_session_socket,
    )

    root, target, srv = _socket_pair_dir()
    os.symlink(target, root / "run" / "jupyter.sock")
    # Act
    # Assert
    with pytest.raises(UnsafeSocket):
        open_session_socket(str(root / "run" / "jupyter.sock"), ME)


def test_the_safe_opener_refuses_a_socket_of_another_uid():
    # Arrange
    from apps.workspace.console_app.services.jupyter_lab._safe_socket import (
        UnsafeSocket,
        open_session_socket,
    )

    root, target, srv = _socket_pair_dir()
    # Act
    # Assert
    with pytest.raises(UnsafeSocket):
        open_session_socket(str(target), ME + 1)


def test_the_safe_opener_connects_to_the_sessions_own_socket():
    # Arrange
    from apps.workspace.console_app.services.jupyter_lab._safe_socket import (
        open_session_socket,
    )

    root, target, srv = _socket_pair_dir()
    # Act
    conn = open_session_socket(str(target), ME)
    # Assert
    assert conn.getpeername() in (str(target), b"", "")


def test_the_status_probe_does_not_follow_a_planted_symlink(
    configured, fake_slurm, owner, project
):
    # Arrange: the probe target is a symlink to a socket that answers 200.
    import http.server
    import socketserver
    import threading

    root = Path(tempfile.mkdtemp(prefix="h1p", dir="/tmp"))
    real = root / "evil.sock"

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True

    server = S(str(real), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    (root / "run").mkdir()
    os.symlink(real, root / "run" / "jupyter.sock")
    service = _row(
        project, owner, uid=ME, socket_path=str(root / "run" / "jupyter.sock")
    )
    ProjectService.objects.filter(pk=service.pk).update(status="starting")
    service.refresh_from_db()
    fake_slurm.set(FAKE_SQUEUE_STATE="RUNNING", FAKE_SQUEUE_UID=str(ME))
    # Act
    status = refresh_status(service)
    server.shutdown()
    # Assert
    assert status == "starting"


# -- H2: notebook domain must be another registrable domain -----------------------


@pytest.mark.parametrize(
    "hub_hosts, nb",
    [(["scitex.ai"], "nb.scitex.ai"), (["app.scitex.ai"], "nb.scitex.ai"),
     ([".scitex.ai"], "x.y.scitex.ai")],
)  # fmt: skip
def test_a_notebook_domain_in_the_hubs_registrable_domain_is_refused(
    settings, hub_hosts, nb
):
    # Arrange
    settings.ALLOWED_HOSTS = hub_hosts
    settings.SCITEX_HUB_JUPYTER_NB_DOMAIN = nb
    # Act
    # Assert
    with pytest.raises(ValidationError, match="registrable domain"):
        _isolated.require_notebook_domain()


def test_a_cookie_domain_in_the_same_registrable_domain_is_refused(settings):
    # Arrange
    settings.ALLOWED_HOSTS = ["hub.example.org"]
    settings.SESSION_COOKIE_DOMAIN = ".scitex.ai"
    settings.SCITEX_HUB_JUPYTER_NB_DOMAIN = "nb.scitex.ai"
    # Act
    # Assert
    with pytest.raises(ValidationError, match="registrable domain"):
        _isolated.require_notebook_domain()


def test_n5_a_wildcard_allowed_hosts_still_compares_against_the_hub_origin(settings):
    # Arrange: dev settings leave only "*" in ALLOWED_HOSTS.
    settings.ALLOWED_HOSTS = ["*"]
    settings.SCITEX_HUB_JUPYTER_HUB_ORIGIN = "https://scitex.ai"
    settings.SCITEX_HUB_JUPYTER_NB_DOMAIN = "nb.scitex.ai"
    # Act
    # Assert
    with pytest.raises(ValidationError, match="registrable domain"):
        _isolated.require_notebook_domain()


def test_n5_no_concrete_hub_host_refuses(settings):
    # Arrange: "*" only and no hub origin: nothing to compare against.
    settings.ALLOWED_HOSTS = ["*"]
    settings.SCITEX_HUB_JUPYTER_HUB_ORIGIN = ""
    settings.SCITEX_HUB_JUPYTER_NB_DOMAIN = "scitexusercontent.com"
    # Act
    # Assert
    with pytest.raises(ValidationError, match="HUB_ORIGIN"):
        _isolated.require_notebook_domain()


def test_a_separate_registrable_domain_is_accepted(settings):
    # Arrange
    settings.ALLOWED_HOSTS = ["scitex.ai", "localhost", "127.0.0.1"]
    settings.SCITEX_HUB_JUPYTER_NB_DOMAIN = "scitexusercontent.com"
    # Act
    domain = _isolated.require_notebook_domain()
    # Assert
    assert domain == "scitexusercontent.com"


# -- M1: revocation fails closed ------------------------------------------------------


def test_cancel_does_not_depend_on_start_preconditions(
    settings, configured, owner, project
):
    # Arrange: no notebook domain any more; cancelling must still reach the helper.
    service = _row(project, owner)
    settings.SCITEX_HUB_JUPYTER_NB_DOMAIN = ""
    # Act
    stop_service(service, "user")
    # Assert
    assert str(service.service_id) in _cancelled_sids(configured)


def test_an_unconfirmed_cancel_leaves_the_row_stopping(
    settings, configured, owner, project
):
    # Arrange: the helper cannot be reached.
    service = _row(project, owner)
    settings.SCITEX_HUB_JUPYTER_HELPER_SOCKET = "/nonexistent/helper.sock"
    # Act
    stop_service(service, "user")
    # Assert
    service.refresh_from_db()
    assert service.status == "stopping"


def test_an_unconfirmed_cancel_raises_an_alarm(
    settings, configured, owner, project, caplog
):
    # Arrange
    service = _row(project, owner)
    settings.SCITEX_HUB_JUPYTER_HELPER_SOCKET = "/nonexistent/helper.sock"
    # Act
    with caplog.at_level(logging.CRITICAL):
        stop_service(service, "user")
    # Assert
    assert any(
        r.levelno == logging.CRITICAL and "cancel" in r.getMessage()
        for r in caplog.records
    )


def test_a_stopping_row_is_retried_until_the_cancel_is_confirmed(
    settings, configured, owner, project
):
    # Arrange
    service = _row(project, owner)
    settings.SCITEX_HUB_JUPYTER_HELPER_SOCKET = "/nonexistent/helper.sock"
    stop_service(service, "user")
    settings.SCITEX_HUB_JUPYTER_HELPER_SOCKET = configured.socket_path
    # Act
    ProjectServiceManager().cleanup_idle_services()
    # Assert
    service.refresh_from_db()
    assert service.status == "stopped"


# -- M5: user deletion and ownership transfer cancel jobs --------------------------


def test_deleting_a_user_cancels_their_session(configured, member, project):
    # Arrange
    service = _row(project, member)
    sid = str(service.service_id)
    # Act
    member.delete()
    # Assert
    assert sid in _cancelled_sids(configured)


def test_a_user_whose_session_cannot_be_cancelled_is_not_deleted(
    settings, configured, member, project
):
    # Arrange: fail closed rather than orphan a running job.
    _row(project, member)
    settings.SCITEX_HUB_JUPYTER_HELPER_SOCKET = "/nonexistent/helper.sock"
    # Act
    try:
        with transaction.atomic():  # Collector.delete uses no savepoint
            member.delete()
    except Exception:
        pass
    # Assert
    assert User.objects.filter(pk=member.pk).exists()


def test_transferring_ownership_stops_the_previous_owners_sessions(
    configured, owner, member, project
):
    # Arrange
    service = _row(project, owner)
    # Act
    project.owner = member
    project.save()
    # Assert
    service.refresh_from_db()
    assert service.status == "stopped"
