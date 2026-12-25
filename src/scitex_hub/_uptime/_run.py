#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: src/scitex_hub/_uptime/_run.py

"""One run of the off-host probe: load state, probe, decide, notify, save.

The mail rail is a scitex-notification *profile* (default ``ops``: From
``no-reply@scitex.ai`` To ``dev@scitex.ai``, configured on the probe host
as ``SCITEX_NOTIFICATION_PROFILE_OPS_*``). There is no fallback to any
other mail path: an unconfigured profile is a loud failure, never a
silent reroute to a personal inbox.

The sender is injected (``send``), so the tests drive this with a real
function that records what it was given, and the CLI passes the profile
rail.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from ._decide import Config, Notice, UptimeState, decide, revert
from ._probe import ProbeResult, probe

__all__ = [
    "DEFAULT_PROFILE",
    "RunOutcome",
    "default_state_file",
    "load_state",
    "profile_sender",
    "run_once",
    "save_state",
    "show_state",
]

#: scitex-notification profile used for ops alarms (operator, 2026-11-27).
DEFAULT_PROFILE = "ops"

#: A retried send of one event inside this window is not mailed twice.
DEDUPE_WINDOW_S = 7 * 24 * 3600.0

#: ``send(notice) -> status``; raising means "not delivered".
Sender = Callable[[Notice], str]

_STATE_ROOT = Path.home() / ".scitex" / "hub" / "runtime" / "uptime"


def default_state_file(url: str) -> Path:
    """``~/.scitex/hub/runtime/uptime/<slug-of-url>.json``."""
    slug = re.sub(r"[^A-Za-z0-9]+", "-", url.split("://", 1)[-1]).strip("-")
    return _STATE_ROOT / f"{slug or 'default'}.json"


def load_state(path: Path) -> UptimeState:
    """The remembered state, or a fresh one for a first run."""
    try:
        return UptimeState.from_dict(json.loads(Path(path).read_text()))
    except FileNotFoundError:
        return UptimeState()


def save_state(path: Path, state: UptimeState) -> None:
    """Atomic write: a crash mid-write must not lose the down flag."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state.to_dict(), indent=2, sort_keys=True))
    os.replace(tmp, path)


def profile_sender(profile: str = DEFAULT_PROFILE, dry_run: bool = False) -> Sender:
    """Send notices as a scitex-notification profile; raise on any failure."""

    def send(notice: Notice) -> str:
        from scitex_notification import send_with_profile

        result = send_with_profile(
            profile,
            notice.subject,
            notice.body,
            dedupe_key=f"scitex-hub-uptime:{notice.key}",
            dedupe_window_s=DEDUPE_WINDOW_S,
            dry_run=dry_run,
        )
        status = str(result.get("status"))
        if status not in ("sent", "suppressed", "dry_run"):
            raise RuntimeError(f"profile {profile!r} send returned status={status!r}")
        return status

    return send


@dataclass
class RunOutcome:
    """What one run did. ``exit_code`` is 1 when a notice was not delivered."""

    probe: ProbeResult
    state: UptimeState
    sent: list[dict] = field(default_factory=list)
    failed: list[dict] = field(default_factory=list)
    dry_run: bool = False

    @property
    def exit_code(self) -> int:
        return 1 if self.failed else 0

    def to_dict(self) -> dict:
        return {
            "probe": self.probe.to_dict(),
            "state": self.state.to_dict(),
            "sent": self.sent,
            "failed": self.failed,
            "dry_run": self.dry_run,
        }


def run_once(
    url: str,
    state_file: Path,
    send: Sender,
    config: Config = Config(),
    timeout_s: float = 10.0,
    expect_status: int = 200,
    cafile: Optional[str] = None,
    dry_run: bool = False,
    now: Optional[float] = None,
) -> RunOutcome:
    """Probe ``url`` once and send whatever the transition calls for.

    ``dry_run`` probes and decides but neither sends for real nor writes
    the state file, so a manual dry run cannot swallow a pending notice.
    """
    previous = load_state(state_file)
    result = probe(url, timeout_s=timeout_s, expect_status=expect_status, cafile=cafile)
    state, notices = decide(
        previous, result, time.time() if now is None else now, config
    )
    outcome = RunOutcome(probe=result, state=state, dry_run=dry_run)
    for notice in notices:
        entry = {"kind": notice.kind, "subject": notice.subject}
        try:
            entry["status"] = send(notice)
            outcome.sent.append(entry)
        except Exception as exc:  # noqa: BLE001 -- reported, retried next run
            entry["error"] = f"{type(exc).__name__}: {exc}"[:300]
            outcome.failed.append(entry)
            state = revert(state, notice)
    outcome.state = state
    if not dry_run:
        save_state(state_file, state)
    return outcome


def show_state(state_file: Path, max_age_s: float, now: Optional[float] = None) -> dict:
    """Heartbeat view for an outside check: is the probe itself alive?"""
    now = time.time() if now is None else now
    if not Path(state_file).exists():
        return {"ok": False, "reason": "no state file: the probe never ran here"}
    state = load_state(state_file)
    age = None if state.last_run_at is None else now - state.last_run_at
    fresh = age is not None and age <= max_age_s
    return {
        "ok": fresh,
        "reason": (
            f"last run {age:.0f}s ago" if age is not None else "state has no last run"
        )
        + ("" if fresh else f" (stale: limit {max_age_s:g}s)"),
        "age_s": None if age is None else round(age, 1),
        "state": state.to_dict(),
    }


# EOF
