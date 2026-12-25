"""The socket front door: kernel-verified caller uid, error codes, audit without tokens."""

from __future__ import annotations

import json
import socket

from scitex_jupyter_helper.server import handle

from .conftest import FAKE_HUB_UID


def _roundtrip(cfg, state, payload: bytes) -> dict:
    client, server = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    with client, server:
        client.sendall(payload)
        handle(cfg, state, server)
        return json.loads(client.recv(65536).decode())


def test_the_hub_uid_gets_a_health_answer(host):
    # Arrange
    cfg = host.config()
    # Act
    reply = _roundtrip(cfg, host.state(), b'{"verb": "health"}\n')
    # Assert
    assert reply["ok"] is True and reply["sif_verified"] is True


def test_any_other_uid_is_forbidden(host):
    # Arrange: the hub is configured as a different uid than this process.
    cfg = host.config(hub_uid=FAKE_HUB_UID)
    # Act
    reply = _roundtrip(cfg, host.state(), b'{"verb": "health"}\n')
    # Assert
    assert reply == {"ok": False, "error": "forbidden"}


def test_a_listed_client_uid_is_served(host):
    # Arrange: the hub is another uid, this process is an extra client
    import os

    cfg = host.config(hub_uid=FAKE_HUB_UID, client_uids=[os.getuid()])
    # Act
    reply = _roundtrip(cfg, host.state(), b'{"verb": "health"}\n')
    # Assert
    assert reply["ok"] is True


def test_a_malformed_request_answers_its_code(host):
    # Arrange
    cfg = host.config()
    # Act
    reply = _roundtrip(cfg, host.state(), b'{"verb": "submit"}\n')
    # Assert
    assert reply == {"ok": False, "error": "missing_field"}


def test_health_reports_a_tampered_image_as_unverified(host):
    # Arrange
    cfg = host.config()
    host.sif.write_bytes(b"EVIL")
    # Act
    reply = _roundtrip(cfg, host.state(), b'{"verb": "health"}\n')
    # Assert
    assert reply["sif_verified"] is False


def test_the_audit_log_records_requests_without_the_token(host):
    # Arrange
    cfg = host.config()
    token = "D" * 43
    req = {"verb": "submit", "service_id": "0b3f6f7e-1a2b-4c3d-8e9f-0123456789ab",
           "project_id": 9, "uid": 20001, "token": token, "mode": "rw",
           "cpus": 1, "mem_gb": 1, "time_min": 1}  # fmt: skip
    # Act
    _roundtrip(cfg, host.state(), json.dumps(req).encode() + b"\n")
    # Assert
    audit = (host.state_dir / "audit.log").read_text()
    assert '"verb": "submit"' in audit and token not in audit


def test_the_socket_is_reachable_only_by_the_hub_group(host, tmp_path):
    # Arrange
    import os
    import stat
    import tempfile
    import threading
    from pathlib import Path

    from scitex_jupyter_helper.server import serve

    cfg = host.config()
    # Unix socket paths are limited to ~108 bytes; keep this one short.
    sock = Path(tempfile.mkdtemp(prefix="hs", dir="/tmp")) / "h.sock"
    threading.Thread(target=serve, args=(cfg, str(sock)), daemon=True).start()
    for _ in range(100):
        if sock.exists():
            break
        threading.Event().wait(0.02)
    # Act
    st = os.stat(sock)
    # Assert
    assert (stat.S_IMODE(st.st_mode), st.st_gid) == (0o660, cfg.hub_gid)
