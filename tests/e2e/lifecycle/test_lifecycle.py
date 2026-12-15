#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Beta lifecycle walk on a deployed hub: user, execution environment, billing.

WHY. The beta gate (operator, 2026-12-16): a working billing channel, and the
user, execution-environment and billing lifecycles running end to end on a
prepared golden path that outsiders can use. This is that check, automated and
repeatable. One throwaway account (``golden-<date>-<n>``) walks every stage;
each step asserts what the user sees and leaves a screenshot; the account is
deleted at the end (``conftest._cleanup`` is the safety net).

Steps live in ``_steps.py`` and run in walk order. A step whose prerequisite
did not pass is recorded BLOCKED (skipped), so one cause fails once.

Run with ``make lifecycle-e2e`` (see the Makefile for the dev-hub example).
"""

from __future__ import annotations

import time

import pytest

from ._steps import STEPS, Ctx, Step
from .conftest import BASE_URL, Row

pytestmark = pytest.mark.skipif(
    not BASE_URL, reason="lifecycle suite: set SCITEX_E2E_LIFECYCLE_BASE_URL to run it"
)


def _execute(step: Step, run, page, browser_ctx) -> Row:
    ctx = Ctx(run, page, browser_ctx, step.sid)
    t0 = time.monotonic()
    try:
        step.fn(ctx)
        status, detail = "PASS", ctx.detail
    except Exception as exc:  # noqa: BLE001 - every failure becomes a reported row
        status = "FAIL"
        msg = f"{type(exc).__name__}: {exc}".strip()
        detail = f"{ctx.detail} | {msg}" if ctx.detail else msg
    if not ctx.shot_name:
        ctx.shot("fail" if status == "FAIL" else "")
    row = Row(
        step.group,
        step.sid,
        step.title,
        status,
        detail[:900],
        ctx.shot_name,
        round(time.monotonic() - t0, 1),
    )
    run.add(row)
    return row


def _skip_if_blocked(step: Step, run) -> None:
    """Record BLOCKED and skip when a prerequisite step did not pass."""
    missing = [n for n in step.needs if n not in run.passed]
    if missing:
        why = f"needs {', '.join(missing)}"
        run.add(Row(step.group, step.sid, step.title, "BLOCKED", why))
        pytest.skip(f"BLOCKED: {why}")


@pytest.mark.parametrize("step", STEPS, ids=[s.sid for s in STEPS])
def test_lifecycle_step_shows_expected_result(step, run, lc_page, lc_browser_ctx):
    # Arrange
    _skip_if_blocked(step, run)
    # Act
    row = _execute(step, run, lc_page, lc_browser_ctx)
    # Assert
    assert row.status == "PASS", f"{step.sid} {step.title}: {row.detail}"
