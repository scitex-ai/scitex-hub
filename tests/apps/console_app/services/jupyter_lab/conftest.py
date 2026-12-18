"""Fixtures for project JupyterLab: users, projects, and real loopback servers.

No patching: SLURM is the ``fake_slurm`` executables from the parent
conftest, Jupyter is a real tiny HTTP server on 127.0.0.1 that records what
reached it, and settings are set through pytest-django's ``settings``.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from django.contrib.auth.models import User

from apps.infra.project_app.models import Project, ProjectMembership
from apps.workspace.console_app.models import ProjectService
from apps.workspace.console_app.services.jupyter_lab._isolation import (
    ISOLATION_MARKER,
)

TOKEN = "t" * 43
NODE = "node01"
BIND_IP = "172.17.0.1"


class _JupyterHandler(BaseHTTPRequestHandler):
    """Answers like Jupyter: 200 JSON for everything, sets two cookies."""

    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        self.server.requests.append(
            {
                "method": self.command,
                "path": self.path,
                "headers": dict(self.headers.items()),
                "body": body,
            }
        )
        payload = self.server.payload
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Set-Cookie", "_xsrf=2|abc|def|1; Path=/")
        self.send_header("Set-Cookie", "username-jupyter=secret; Path=/")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = _answer

    def log_message(self, *args, **kwargs):
        return


class LoopbackJupyter:
    def __init__(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _JupyterHandler)
        self.server.requests = []
        self.server.payload = json.dumps({"started": "now"}).encode()
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def requests(self):
        return self.server.requests

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


HUB_ORIGIN = "https://hub.example.org"


@pytest.fixture(autouse=True)
def hub_origin(settings):
    """Every isolated setup needs the hub's own origin (review N5, L1); tests
    that exercise its absence or a specific value override it."""
    settings.SCITEX_HUB_JUPYTER_HUB_ORIGIN = HUB_ORIGIN
    return HUB_ORIGIN


@pytest.fixture
def upstream():
    server = LoopbackJupyter()
    yield server
    server.stop()


@pytest.fixture
def victim():
    server = LoopbackJupyter()
    yield server
    server.stop()


@pytest.fixture
def closed_port():
    """A port with nothing listening (bound, then released)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def owner(db):
    return User.objects.create_user(username="alice", password="pw-not-used")


@pytest.fixture
def member(db):
    return User.objects.create_user(username="bob", password="pw-not-used")


@pytest.fixture
def stranger(db):
    return User.objects.create_user(username="mallory", password="pw-not-used")


@pytest.fixture
def project(owner, member):
    project = Project.objects.create(
        owner=owner, name="EEG", slug="eeg", visibility="public"
    )
    ProjectMembership.objects.create(project=project, user=member)
    return project


@pytest.fixture
def other_project(stranger):
    return Project.objects.create(owner=stranger, name="Other", slug="other")


def jupyter_settings(settings, ports, **overrides):
    """Point the hub at 127.0.0.1 with a port range covering ``ports``."""
    values = {
        "SCITEX_HUB_JUPYTER_NODE": NODE,
        "SCITEX_HUB_JUPYTER_BIND_IP": BIND_IP,
        "SCITEX_HUB_JUPYTER_GATEWAY_HOST": "127.0.0.1",
        "SCITEX_HUB_JUPYTER_PORT_MIN": min(ports),
        "SCITEX_HUB_JUPYTER_PORT_MAX": max(ports),
        "SCITEX_HUB_JUPYTER_MAX_PER_PROJECT": 1,
        "SCITEX_HUB_JUPYTER_MAX_TOTAL": 2,
        "SCITEX_HUB_JUPYTER_PARTITION": "express",
        "SCITEX_HUB_JUPYTER_CPUS": 2,
        "SCITEX_HUB_JUPYTER_MEM_GB": 4,
        "SCITEX_HUB_JUPYTER_TIME": 59,
        "ALLOWED_HOSTS": ["testserver"],
    }
    values.update(overrides)
    for key, value in values.items():
        setattr(settings, key, value)


def make_service(project, port, *, status="running", fresh=True, **config):
    """A ProjectService row as the isolated launcher writes it (job id 4242)."""
    values = {
        "isolation": ISOLATION_MARKER,
        "node": NODE,
        "bind_ip": BIND_IP,
        "gateway_host": "127.0.0.1",
        "port": port,
        "token": TOKEN,
        "base_url": f"/{project.owner.username}/{project.slug}/jupyter/",
        "slurm_job_id": "4242",
    }
    if fresh:
        values.update(healthy=True, checked_at=time.time())
    values.update(config)
    return ProjectService.objects.create(
        project=project,
        user=project.owner,
        service_type="jupyter",
        port=port,
        status=status,
        config=values,
    )
