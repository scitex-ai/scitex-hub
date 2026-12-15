#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/scitex_hub/_uptime/conftest.py

"""A real local HTTP(S) server whose status the test switches (200 / 503)."""

from __future__ import annotations

import http.server
import shutil
import ssl
import subprocess
import threading
from pathlib import Path

import pytest


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 -- http.server naming
        self.server.hits += 1
        status = self.server.status
        body = b"ok" if status == 200 else b"unavailable"
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def _serve(server):
    server.status = 200
    server.hits = 0
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


@pytest.fixture
def http_server():
    server = _serve(http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler))
    server.url = f"http://127.0.0.1:{server.server_address[1]}/healthz/"
    yield server
    server.shutdown()
    server.server_close()


def make_cert(tmp_path: Path, days: int) -> tuple[Path, Path]:
    """Self-signed localhost certificate valid for ``days`` days."""
    if shutil.which("openssl") is None:
        pytest.skip("openssl is required to mint a test certificate")
    cert, key = tmp_path / f"cert{days}.pem", tmp_path / f"key{days}.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key),
            "-out",
            str(cert),
            "-days",
            str(days),
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost",
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return cert, key


@pytest.fixture
def https_server_factory(tmp_path):
    servers = []

    def start(days: int):
        cert, key = make_cert(tmp_path, days)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        _serve(server)
        server.url = f"https://localhost:{server.server_address[1]}/healthz/"
        server.cafile = str(cert)
        servers.append(server)
        return server

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


# EOF
