"""Fixes from the independent review (2026-12-04), helper side: M3, M4, L4, L5, I4."""

from __future__ import annotations

import json
import socket
import stat
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import pytest
from scitex_jupyter_helper import jobs, projects
from scitex_jupyter_helper.accounts import ensure_identity
from scitex_jupyter_helper.errors import HelperError
from scitex_jupyter_helper.server import serve
from scitex_jupyter_helper.template import JobSpec, render

from .conftest import FAKE_HUB_UID, ME, MY_GID

SID = "0b3f6f7e-1a2b-4c3d-8e9f-0123456789ab"


def _short_sock() -> Path:
    # Unix socket paths are limited to ~108 bytes; keep this one short.
    return Path(tempfile.mkdtemp(prefix="rf", dir="/tmp")) / "h.sock"


def _serve(cfg) -> Path:
    sock = _short_sock()
    threading.Thread(target=serve, args=(cfg, str(sock)), daemon=True).start()
    for _ in range(200):
        if sock.exists():
            return sock
        time.sleep(0.01)
    raise RuntimeError("helper did not start")


def _call(sock: Path, payload: bytes, timeout: float = 3.0) -> dict:
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(timeout)
        s.connect(str(sock))
        s.sendall(payload)
        return json.loads(s.recv(65536).decode())


# -- M4: one slow caller must not stall others -------------------------------------


def test_an_idle_connection_does_not_block_another_callers_request(host):
    # Arrange: one client connects and sends nothing (the server waits up to 5 s for it).
    sock = _serve(host.config())
    idle = socket.socket(socket.AF_UNIX)
    idle.connect(str(sock))
    # Act
    started = time.monotonic()
    reply = _call(sock, b'{"verb": "health"}\n', timeout=3.0)
    elapsed = time.monotonic() - started
    idle.close()
    # Assert
    assert reply["ok"] is True and elapsed < 2.0


def _project_cfg(host, **caps):
    host.make_project("alice", "eeg")
    if caps:
        return host.config(gid_min=MY_GID, gid_max=MY_GID, caps=caps)
    return host.config(gid_min=MY_GID, gid_max=MY_GID)


def _ensure(host, cfg, relabel=True):
    return projects.ensure_project(
        cfg, host.state(), project_id=7, gid=MY_GID, owner="alice", slug="eeg",
        relabel_tree=relabel, active_project_ids=set(),
    )  # fmt: skip


def test_a_project_is_relabelled_only_once(host):
    # Arrange
    cfg = _project_cfg(host)
    _ensure(host, cfg)
    # Act
    second = _ensure(host, cfg)
    # Assert
    assert second.get("relabel") == "already_done"


def test_relabel_is_bounded_by_the_configured_entry_cap(host):
    # Arrange: more entries than the cap.
    cfg = _project_cfg(host, max_relabel_entries=10)
    tree = host.data / "alice/proj/eeg"
    for i in range(30):
        (tree / f"f{i}").write_text("x")
    # Act
    # Assert
    with pytest.raises(HelperError, match="project_too_large"):
        _ensure(host, cfg)


# -- M3: disk caps in the job -------------------------------------------------------


def _spec(**kw) -> JobSpec:
    values = dict(
        uid=20001, gid=1_000_007, project_dir=Path("/p"), project_folder="64512:77", dataset_root=Path("/d"),
        session_dir=Path("/s"), sif_path=Path("/i.sif"), apptainer=Path("/usr/bin/apptainer"),
        token="B" * 43, max_pids=256, mode="rw", max_log_mb=1, max_file_mb=2,
    )  # fmt: skip
    values.update(kw)
    return JobSpec(**values)


def test_the_job_log_is_capped(tmp_path):
    # Arrange: run the template's own log line with a 1 MiB cap, then write 3 MiB.
    line = next(ln for ln in render(_spec()).splitlines() if ln.startswith("exec >"))
    line = line.replace("/s/log", str(tmp_path / "log"))
    # Act
    subprocess.run(
        ["bash", "-c", line + "\nhead -c 3145728 /dev/zero; sleep 0.5"], check=False
    )
    time.sleep(0.5)
    # Assert
    assert (tmp_path / "log").stat().st_size <= 1024 * 1024


def test_a_single_file_in_the_job_is_capped(tmp_path):
    # Arrange
    line = next(ln for ln in render(_spec()).splitlines() if ln.startswith("ulimit -f"))
    # Act
    subprocess.run(
        ["bash", "-c", f"{line}; head -c 4194304 /dev/zero > {tmp_path / 'big'}"],
        capture_output=True, check=False,
    )  # fmt: skip
    # Assert
    assert (tmp_path / "big").stat().st_size <= 2 * 1024 * 1024


# -- L4: compute uids outside subuid ranges ---------------------------------------


def test_a_compute_uid_inside_a_subuid_range_is_refused(host):
    # Arrange: the scratch etc has someone:231072:65536.
    cfg = host.config(uid_max=999_999, gid_min=1_000_000, gid_max=1_999_999)
    # Act
    # Assert
    with pytest.raises(HelperError, match="uid_in_subid_range"):
        ensure_identity(cfg, host.state(), 231_100, "alice")


# -- L5: session dirs reachable only by the job uid and the hub group --------------


@pytest.fixture
def ready(host, uid_is_a_group):
    host.add_passwd(f"scitex-u{ME}:x:{ME}:{ME}::/nonexistent:/usr/sbin/nologin")
    (host.etc / "locked").write_text(f"scitex-u{ME}\n")
    host.make_project("alice", "eeg")
    host.seed_state("identities", {str(ME): "alice"})
    host.seed_state(
        "projects", {"7": host.project_record("alice", "eeg", 1_000_007)}
    )
    host.cfg = host.config(uid_min=ME, uid_max=ME, hub_uid=FAKE_HUB_UID, hub_gid=MY_GID)
    return host


@pytest.mark.parametrize("sub", ["", "run"])
def test_session_and_run_dirs_are_0710_with_the_hub_group(ready, sub):
    # Arrange
    req = dict(service_id=SID, project_id=7, uid=ME, token="C" * 43, mode="rw",
               cpus=1, mem_gb=1, time_min=5)  # fmt: skip
    jobs.submit(ready.cfg, ready.state(), req)
    # Act
    st = (ready.sessions / SID / sub).stat()
    # Assert
    assert (stat.S_IMODE(st.st_mode), st.st_gid) == (0o710, MY_GID)


# -- I4: pathological input still gets an audited reply ----------------------------


def test_corrupt_helper_state_still_gets_a_reply_and_an_audit_row(host):
    # Arrange: State._read raises ValueError on a non-object jobs.json. Before the
    # fix handle() let it escape: no reply, no audit row.
    host.seed_state("jobs", [])
    sock = _serve(host.config())
    # Act
    reply = _call(sock, b'{"verb": "cancel", "service_id": "' + SID.encode() + b'"}\n')
    # Assert
    audit = (host.state_dir / "audit.log").read_text()
    assert (
        reply == {"ok": False, "error": "internal_error"} and "internal_error" in audit
    )
