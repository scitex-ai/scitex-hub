#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: src/scitex_hub/_uptime/_decide.py

"""Turn one probe result plus the remembered state into notices. Pure.

The in-app twin (``apps.infra.public_app.tasks.health.check_site_health``)
runs inside prod celery on the prod host, so a host or celery outage
silences the very alarm that should report it. This module is the
decision half of the OFF-HOST probe; it keeps the in-app semantics (alarm
after N consecutive misses, one recovery notice) and adds two things only
an outside observer can do honestly:

* TRANSITIONS, NOT STATES. A down site is announced once; a site that
  stays down for an hour does not mail sixty times. Recovery is announced
  once, with the outage length.
* A DEAD-MAN GAP. Every run records when it ran. A run that finds the
  previous one much older than the cadence says so: "the probe did not run
  from T1 to T2; outages in that window were not observed". Without it, a
  stopped timer reads exactly like a healthy site.

Flags such as ``down_alerted`` are set HERE, optimistically; the caller
reverts one with :func:`revert` when its notice could not be delivered, so
the next run tries again instead of believing someone was told.
"""

from __future__ import annotations

import socket
import time
from dataclasses import asdict, dataclass, field, fields
from typing import Optional

from ._probe import ProbeResult

__all__ = [
    "Config",
    "Notice",
    "UptimeState",
    "decide",
    "revert",
]

DOWN = "down"
RECOVERED = "recovered"
GAP = "gap"
TLS_EXPIRING = "tls_expiring"
TLS_RENEWED = "tls_renewed"


@dataclass(frozen=True)
class Config:
    """The thresholds a run is judged by."""

    #: Consecutive failed probes before the site is declared down. Three at
    #: a one-minute cadence matches the in-app task and rides out a blip.
    threshold: int = 3
    #: The cadence the timer runs at, in seconds.
    interval_s: float = 60.0
    #: A gap longer than this many intervals is reported as a dead-man gap.
    gap_intervals: float = 5.0
    #: Warn when the certificate expires in fewer days than this.
    tls_warn_days: float = 14.0

    def __post_init__(self) -> None:
        if self.threshold < 1:
            raise ValueError("threshold must be >= 1")
        if self.interval_s <= 0 or self.gap_intervals <= 1:
            raise ValueError("interval must be > 0 and gap_intervals > 1")


@dataclass
class UptimeState:
    """Everything one run hands to the next. JSON-serialisable."""

    url: str = ""
    runs: int = 0
    consecutive_failures: int = 0
    first_failure_at: Optional[float] = None
    down_alerted: bool = False
    last_run_at: Optional[float] = None
    last_ok_at: Optional[float] = None
    last_error: Optional[str] = None
    last_status: Optional[int] = None
    tls_alerted: bool = False
    cert_not_after: Optional[float] = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "UptimeState":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass(frozen=True)
class Notice:
    """One message to send. ``key`` is stable per event, so a retried send
    of the same event is deduplicated by the mail rail."""

    kind: str
    subject: str
    body: str
    key: str = ""
    meta: dict = field(default_factory=dict)


def _iso(ts: Optional[float]) -> str:
    if ts is None:
        return "-"
    return time.strftime("%Y-%m-%d %H:%M:%S %Z", time.localtime(ts))


def _minutes(seconds: float) -> str:
    return f"{seconds / 60:.0f} min"


def decide(
    state: UptimeState,
    result: ProbeResult,
    now: float,
    config: Config = Config(),
    observer: Optional[str] = None,
) -> tuple[UptimeState, list[Notice]]:
    """Return the next state and the notices this run must send."""
    host = observer or socket.gethostname()
    s = UptimeState.from_dict(state.to_dict())
    s.url = result.url
    notices: list[Notice] = []
    footer = f"\nURL: {result.url}\nObserved from: {host} (off-host probe)\n"

    # Dead-man gap: the previous run is much older than the cadence.
    gap_limit = config.interval_s * config.gap_intervals
    if s.last_run_at is not None and now - s.last_run_at > gap_limit:
        notices.append(
            Notice(
                kind=GAP,
                subject=f"[SciTeX] Uptime probe was not running ({_minutes(now - s.last_run_at)})",
                body=(
                    f"The off-host uptime probe did not run from {_iso(s.last_run_at)} "
                    f"to {_iso(now)} ({_minutes(now - s.last_run_at)}; expected every "
                    f"{config.interval_s:g}s).\nOutages in that window were NOT observed. "
                    "Check the probe host and its timer." + footer
                ),
                key=f"gap:{s.last_run_at:.0f}",
            )
        )

    s.runs += 1
    s.last_run_at = now
    s.last_status = result.status

    if result.ok:
        if s.down_alerted:
            since = s.first_failure_at or now
            notices.append(
                Notice(
                    kind=RECOVERED,
                    subject="[SciTeX] Site recovered",
                    body=(
                        f"The site answers again (HTTP {result.status}, "
                        f"{result.elapsed_s}s).\nDown since: {_iso(since)} "
                        f"({_minutes(now - since)})." + footer
                    ),
                    key=f"recovered:{since:.0f}",
                )
            )
            s.down_alerted = False
        s.consecutive_failures = 0
        s.first_failure_at = None
        s.last_ok_at = now
        s.last_error = None
    else:
        s.consecutive_failures += 1
        if s.first_failure_at is None:
            s.first_failure_at = now
        s.last_error = result.error
        if s.consecutive_failures >= config.threshold and not s.down_alerted:
            notices.append(
                Notice(
                    kind=DOWN,
                    subject="[SciTeX] Site down",
                    body=(
                        f"{s.consecutive_failures} consecutive probes failed.\n"
                        f"Last error: {result.error}\n"
                        f"First failure: {_iso(s.first_failure_at)}\n"
                        f"Last success: {_iso(s.last_ok_at)}\n"
                        "This probe runs outside the prod host, so it also fires "
                        "when the whole host or its task queue is down." + footer
                    ),
                    key=f"down:{s.first_failure_at:.0f}",
                )
            )
            s.down_alerted = True

    # Certificate expiry, read from the same connection (no extra request).
    if result.cert_not_after is not None:
        s.cert_not_after = result.cert_not_after
        days_left = (result.cert_not_after - now) / 86400.0
        if days_left < config.tls_warn_days and not s.tls_alerted:
            notices.append(
                Notice(
                    kind=TLS_EXPIRING,
                    subject=f"[SciTeX] TLS certificate expires in {days_left:.1f} days",
                    body=(
                        f"The certificate expires {_iso(result.cert_not_after)} "
                        f"({days_left:.1f} days; warn below {config.tls_warn_days:g}).\n"
                        "Renewal appears not to have run." + footer
                    ),
                    key=f"tls:{result.cert_not_after:.0f}",
                    meta={"days_left": round(days_left, 2)},
                )
            )
            s.tls_alerted = True
        elif days_left >= config.tls_warn_days and s.tls_alerted:
            notices.append(
                Notice(
                    kind=TLS_RENEWED,
                    subject="[SciTeX] TLS certificate renewed",
                    body=(
                        f"The certificate now expires {_iso(result.cert_not_after)} "
                        f"({days_left:.0f} days)." + footer
                    ),
                    key=f"tls-renewed:{result.cert_not_after:.0f}",
                )
            )
            s.tls_alerted = False

    return s, notices


def revert(state: UptimeState, notice: Notice) -> UptimeState:
    """Undo the flag a notice set, because the notice was not delivered.

    The next run then sends it again (the stable ``key`` keeps a send that
    actually landed but reported failure from arriving twice).
    """
    s = UptimeState.from_dict(state.to_dict())
    if notice.kind == DOWN:
        s.down_alerted = False
    elif notice.kind == RECOVERED:
        s.down_alerted = True
    elif notice.kind == TLS_EXPIRING:
        s.tls_alerted = False
    elif notice.kind == TLS_RENEWED:
        s.tls_alerted = True
    return s


# EOF
