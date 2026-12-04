"""Sweep: ended sessions lose scratch after an hour and everything after a week."""

from __future__ import annotations

import os

from scitex_jupyter_helper.sweep import LOG_TTL, SCRATCH_TTL, sweep

SID = "0b3f6f7e-1a2b-4c3d-8e9f-0123456789ab"


def _session(host, *, submitted_at: float):
    sess = host.sessions / SID
    (sess / "home").mkdir(parents=True)
    (sess / "run").mkdir()
    (sess / "log").write_text("log")
    host.seed_state("jobs", {SID: {"job_id": "4242", "uid": 20001, "gid": 1,
                                   "project_id": 7, "active": True,
                                   "submitted_at": submitted_at}})  # fmt: skip
    return sess


def test_an_ended_session_loses_scratch_but_keeps_its_log(host):
    # Arrange: the job is gone from squeue.
    sess = _session(host, submitted_at=1000.0)
    # Act
    sweep(host.config(), host.state(), now=1000.0 + SCRATCH_TTL + 1)
    # Assert
    assert not (sess / "home").exists() and (sess / "log").exists()


def test_a_live_session_is_left_alone(host):
    # Arrange
    sess = _session(host, submitted_at=1000.0)
    host.set_squeue([("4242", 20001, "scitex-jupyter-0b3f6f7e")])
    # Act
    sweep(host.config(), host.state(), now=1000.0 + LOG_TTL + 1)
    # Assert
    assert (sess / "home").exists()


def test_an_old_ended_session_is_removed_with_its_record(host):
    # Arrange
    sess = _session(host, submitted_at=1000.0)
    # Act
    sweep(host.config(), host.state(), now=1000.0 + LOG_TTL + 1)
    # Assert
    assert not sess.exists() and SID not in (host.state_dir / "jobs.json").read_text()


def test_sweep_never_follows_a_symlink_planted_in_a_home(host, tmp_path):
    # Arrange
    sess = _session(host, submitted_at=1000.0)
    keep = tmp_path / "keep"
    keep.mkdir()
    (keep / "precious").write_text("x")
    os.symlink(keep, sess / "home" / "escape")
    # Act
    sweep(host.config(), host.state(), now=1000.0 + LOG_TTL + 1)
    # Assert
    assert (keep / "precious").exists()
