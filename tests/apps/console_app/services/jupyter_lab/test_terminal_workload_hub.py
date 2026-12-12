"""Hub side of the terminal workload (operator 1A).

* starting asks the helper for workload "terminal" (closed enum; anything else
  is refused before any side effect);
* opening lands on a terminal only through a fixed path carried in the signed
  hand-off token; the gateway never redirects anywhere else.

Real helper process for the submit; the real gateway app for the hand-off.
"""

from __future__ import annotations

import json

import pytest
from django.core.exceptions import ValidationError
from django.test import Client

from apps.workspace.console_app.models import ProjectService
from apps.workspace.console_app.services.jupyter_lab import _origin
from apps.workspace.console_app.services.jupyter_lab._helper_client import (
    HelperClient,
    HelperError,
)
from apps.workspace.console_app.services.project_service_manager import (
    ProjectServiceManager,
)

from .test_gateway import _handoff, _session, nb, upstream  # noqa: F401  (fixtures)
from .test_review_fixes_hub import _row, helper  # noqa: F401  (helper is a fixture)

pytestmark = pytest.mark.django_db
SID = "0b3f6f7e-1a2b-4c3d-8e9f-0123456789ab"


def _submitted(helper_) -> list[dict]:
    path = helper_.host.state_dir / "audit.log"
    rows = (
        [json.loads(ln) for ln in path.read_text().splitlines()]
        if path.exists()
        else []
    )
    return [r.get("request", {}) for r in rows if r.get("verb") == "submit"]


def _submit(helper_, **extra):
    try:
        HelperClient(helper_.socket_path).submit(
            service_id=SID, project_id=7, uid=20001, token="C" * 43, mode="rw",
            cpus=1, mem_gb=1, time_min=30, **extra,
        )  # fmt: skip
    except HelperError:
        pass  # the scratch host cannot finish a submit without root; the request is audited


def test_the_client_asks_the_helper_for_the_terminal_workload(helper):  # noqa: F811
    # Arrange
    _submit(helper, workload="terminal")
    # Act
    requests = _submitted(helper)
    # Assert
    assert requests and requests[-1].get("workload") == "terminal"


def _wire_request(**extra) -> dict:
    """The exact JSON the client puts on the socket, read by a real Unix server."""
    import socket
    import tempfile
    import threading
    from pathlib import Path

    path = str(Path(tempfile.mkdtemp(prefix="wr", dir="/tmp")) / "s.sock")
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(path)
    srv.listen(1)
    seen = {}

    def serve():
        conn, _ = srv.accept()
        seen["raw"] = conn.recv(65536)
        conn.sendall(b'{"ok": false, "error": "test"}\n')
        conn.close()

    threading.Thread(target=serve, daemon=True).start()
    try:
        HelperClient(path).submit(service_id=SID, project_id=7, uid=20001, token="C" * 43, mode="rw",
                                  cpus=1, mem_gb=1, time_min=30, **extra)  # fmt: skip
    except HelperError:
        pass
    srv.close()
    return json.loads(seen["raw"].decode())


def test_a_jupyter_start_does_not_send_the_field():
    # Arrange: an older installed helper must keep accepting JupyterLab starts.
    # Act
    request = _wire_request()
    # Assert
    assert "workload" not in request


def test_an_unknown_workload_is_refused_before_anything_starts(owner, project):
    # Arrange
    manager = ProjectServiceManager()
    # Act
    # Assert
    with pytest.raises(ValidationError, match="Invalid workload"):
        manager.start_service(owner, project, "jupyter", config={"workload": "bash"})


def test_an_unknown_workload_leaves_no_row(owner, project):
    # Arrange
    try:
        ProjectServiceManager().start_service(
            owner, project, "jupyter", config={"workload": "bash"}
        )
    except ValidationError:
        pass
    # Act
    rows = ProjectService.objects.filter(project=project).count()
    # Assert
    assert rows == 0


def test_a_terminal_handoff_lands_on_a_terminal(nb, owner, project, upstream):  # noqa: F811
    # Arrange
    token = _origin.mint_handoff(
        _session(project, owner, upstream), owner, landing="terminal"
    )
    # Act
    status, headers, _ = _handoff(token)
    # Assert
    assert (status, headers.get(b"location")) == (303, b"/lab/terminals/1")


def test_a_default_handoff_lands_on_jupyterlab(nb, owner, project, upstream):  # noqa: F811
    # Arrange
    token = _origin.mint_handoff(_session(project, owner, upstream), owner)
    # Act
    status, headers, _ = _handoff(token)
    # Assert
    assert (status, headers.get(b"location")) == (303, b"/lab")


def test_an_unknown_landing_falls_back_to_jupyterlab(nb, owner, project, upstream):  # noqa: F811
    # Arrange
    token = _origin.mint_handoff(
        _session(project, owner, upstream), owner, landing="//evil.example"
    )
    # Act
    _, headers, _ = _handoff(token)
    # Assert
    assert headers.get(b"location") == b"/lab"


def test_the_open_view_refuses_an_unknown_target(nb, owner, project):  # noqa: F811
    # Arrange
    _row(project, owner)
    client = Client()
    client.force_login(owner)
    url = (
        f"/apps/console/services/{project.owner.username}/{project.slug}/jupyter/open/"
    )
    # Act
    response = client.post(url, {"target": "/etc/passwd"})
    # Assert
    assert response.status_code == 400
