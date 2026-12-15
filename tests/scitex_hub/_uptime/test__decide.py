#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/scitex_hub/_uptime/test__decide.py

"""The pure transition rules: threshold, once-only, recovery, gap, TLS."""

from __future__ import annotations

from scitex_hub._uptime import Config, ProbeResult, UptimeState, decide, revert

URL = "https://example.test/healthz/"
UP = ProbeResult(url=URL, ok=True, status=200, elapsed_s=0.1)
DOWN = ProbeResult(url=URL, ok=False, status=503, error="HTTP 503 (expected 200)")
CFG = Config(threshold=3, interval_s=60, gap_intervals=5, tls_warn_days=14)


def _walk(results, start=1000.0, state=None, step=60.0):
    """Run ``results`` in order; return the final state and every notice."""
    state = state or UptimeState()
    notices = []
    for i, result in enumerate(results):
        state, new = decide(state, result, start + step * i, CFG, observer="t")
        notices.append(new)
    return state, notices


def _kinds(notices):
    return [[n.kind for n in batch] for batch in notices]


def test_down_is_announced_at_the_threshold_and_only_once():
    # Arrange
    results = [DOWN] * 6
    # Act
    _state, notices = _walk(results)
    # Assert
    assert _kinds(notices) == [[], [], ["down"], [], [], []]


def test_blips_below_the_threshold_stay_silent():
    # Arrange
    results = [DOWN, DOWN, UP, DOWN, DOWN, UP]
    # Act
    _state, notices = _walk(results)
    # Assert
    assert _kinds(notices) == [[]] * 6


def test_recovery_is_announced_once():
    # Arrange
    results = [DOWN, DOWN, DOWN, DOWN, UP, UP]
    # Act
    _state, notices = _walk(results)
    # Assert
    assert _kinds(notices) == [[], [], ["down"], [], ["recovered"], []]


def test_recovery_notice_states_the_outage_length():
    # Arrange
    results = [DOWN, DOWN, DOWN, DOWN, UP]
    # Act
    _state, notices = _walk(results)
    # Assert
    assert "4 min" in notices[4][0].body


def test_probe_gap_is_reported_once():
    # Arrange
    state, _ = _walk([UP])
    # Act
    _state, notices = _walk([UP, UP], start=1000.0 + 3600, state=state)
    # Assert
    assert _kinds(notices) == [["gap"], []]


def test_first_run_reports_no_gap():
    # Arrange
    state = UptimeState()
    # Act
    _state, notices = decide(state, UP, 5_000_000.0, CFG, observer="t")
    # Assert
    assert notices == []


def test_tls_expiring_then_renewed_are_each_announced_once():
    # Arrange
    soon = ProbeResult(url=URL, ok=True, status=200, cert_not_after=1000.0 + 5 * 86400)
    later = ProbeResult(
        url=URL, ok=True, status=200, cert_not_after=1000.0 + 90 * 86400
    )
    # Act
    _state, notices = _walk([soon, soon, later, later])
    # Assert
    assert _kinds(notices) == [["tls_expiring"], [], ["tls_renewed"], []]


def test_reverted_alarm_is_sent_again_with_the_same_key():
    # Arrange
    state, notices = _walk([DOWN, DOWN, DOWN])
    first = notices[2][0]
    state = revert(state, first)
    # Act
    _state, retry = decide(state, DOWN, 1180.0, CFG, observer="t")
    # Assert
    assert [(n.kind, n.key) for n in retry] == [("down", first.key)]


# EOF
