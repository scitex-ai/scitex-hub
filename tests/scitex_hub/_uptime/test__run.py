#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/scitex_hub/_uptime/test__run.py

"""Whole runs against a real server, with a recording sender and real state."""

from __future__ import annotations

import json
import os

import pytest
from click.testing import CliRunner

from scitex_hub._cli.main import main
from scitex_hub._uptime import Config, run_once, show_state

CFG = Config(threshold=3, interval_s=60)


class Recorder:
    """A real sender that keeps what it was given (data, not a mock)."""

    def __init__(self, fail=False):
        self.notices = []
        self.fail = fail

    def __call__(self, notice):
        if self.fail:
            raise ConnectionError("smtp unreachable")
        self.notices.append(notice)
        return "sent"


def _runs(server, state_file, send, statuses, start=1000.0):
    outcome = None
    for i, status in enumerate(statuses):
        server.status = status
        outcome = run_once(
            server.url, state_file, send, CFG, timeout_s=3, now=start + 60 * i
        )
    return outcome


@pytest.fixture
def profile_env():
    """A complete scitex-notification profile; dry runs open no connection."""
    values = {
        "FROM": "no-reply@example.test",
        "TO": "dev@example.test",
        "SMTP_HOST": "smtp.example.test",
        "SMTP_PORT": "587",
        "PASSWORD": "not-a-real-password",
    }
    keys = [f"SCITEX_NOTIFICATION_PROFILE_UPTIMETEST_{k}" for k in values]
    for key, value in zip(keys, values.values()):
        os.environ[key] = value
    yield "uptimetest"
    for key in keys:
        os.environ.pop(key, None)


def test_down_then_recovery_sends_two_notices(http_server, tmp_path):
    # Arrange
    send = Recorder()
    # Act
    _runs(http_server, tmp_path / "s.json", send, [503, 503, 503, 503, 200])
    # Assert
    assert [n.kind for n in send.notices] == ["down", "recovered"]


def test_state_file_remembers_runs_and_clears_the_down_flag(http_server, tmp_path):
    # Arrange
    state_file = tmp_path / "s.json"
    # Act
    _runs(http_server, state_file, Recorder(), [503, 503, 503, 200])
    # Assert
    saved = json.loads(state_file.read_text())
    assert (saved["runs"], saved["down_alerted"]) == (4, False)


def test_undelivered_alarm_fails_the_run(http_server, tmp_path):
    # Arrange
    broken = Recorder(fail=True)
    # Act
    outcome = _runs(http_server, tmp_path / "s.json", broken, [503, 503, 503])
    # Assert
    assert outcome.exit_code == 1


def test_undelivered_alarm_is_retried_on_the_next_run(http_server, tmp_path):
    # Arrange
    state_file = tmp_path / "s.json"
    _runs(http_server, state_file, Recorder(fail=True), [503, 503, 503])
    fixed = Recorder()
    # Act
    _runs(http_server, state_file, fixed, [503], start=1180.0)
    # Assert
    assert [n.kind for n in fixed.notices] == ["down"]


def test_dry_run_writes_no_state(http_server, tmp_path):
    # Arrange
    state_file = tmp_path / "s.json"
    # Act
    run_once(http_server.url, state_file, Recorder(), CFG, timeout_s=3, dry_run=True)
    # Assert
    assert not state_file.exists()


def test_show_reports_a_probe_that_never_ran(tmp_path):
    # Arrange
    state_file = tmp_path / "missing.json"
    # Act
    report = show_state(state_file, 300)
    # Assert
    assert report["ok"] is False


def test_show_reports_a_recent_run_as_alive(http_server, tmp_path):
    # Arrange
    state_file = tmp_path / "s.json"
    _runs(http_server, state_file, Recorder(), [200])
    # Act
    report = show_state(state_file, 300, now=1100.0)
    # Assert
    assert report["ok"] is True


def test_show_reports_an_old_run_as_stale(http_server, tmp_path):
    # Arrange
    state_file = tmp_path / "s.json"
    _runs(http_server, state_file, Recorder(), [200])
    # Act
    report = show_state(state_file, 300, now=2000.0)
    # Assert
    assert (report["ok"], "stale" in report["reason"]) == (False, True)


def test_cli_dry_run_validates_the_named_profile(http_server, tmp_path, profile_env):
    # Arrange
    http_server.status = 503
    args = [
        "uptime",
        "probe",
        "--url",
        http_server.url,
        "--state-file",
        str(tmp_path / "s.json"),
        "--profile",
        profile_env,
        "--threshold",
        "1",
        "--timeout",
        "3",
        "--dry-run",
    ]
    # Act
    result = CliRunner().invoke(main, args)
    # Assert
    assert json.loads(result.output)["sent"][0]["status"] == "dry_run"


def test_cli_unknown_profile_fails_with_exit_code_1(http_server, tmp_path):
    # Arrange
    http_server.status = 503
    args = [
        "uptime",
        "probe",
        "--url",
        http_server.url,
        "--state-file",
        str(tmp_path / "s.json"),
        "--profile",
        "nosuchprofile",
        "--threshold",
        "1",
        "--timeout",
        "3",
        "--yes",
    ]
    # Act
    result = CliRunner().invoke(main, args)
    # Assert
    assert result.exit_code == 1


# EOF
