#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: src/scitex_hub/_uptime/_cli.py

"""``scitex-hub uptime`` -- the click surface over :mod:`._run`.

* ``probe`` -- one GET; mails on a transition. The timer runs this.
* ``show`` -- the probe's own heartbeat; exits 1 when it is stale, so any
  outside check can tell a dead probe from a healthy site.
* ``report-failure`` -- mails that the probe unit itself failed. Wired as
  the unit's ``OnFailure=``, so a crashing probe is not silent.

Output is JSON on stdout (``--json`` is accepted for uniformity). No
Django import anywhere on this path.
"""

from __future__ import annotations

import json
import socket
import sys
import time
from pathlib import Path
from typing import Optional

import click

from scitex_hub._cli._click_compat import spec_group_kwargs
from scitex_hub._cli._flags import confirm_or_abort, yes_flag

from ._decide import Config, Notice
from ._run import (
    DEFAULT_PROFILE,
    default_state_file,
    profile_sender,
    run_once,
    show_state,
)

__all__ = ["uptime"]

_CONTEXT_SETTINGS = {"help_option_names": ["-h", "--help"]}


def _echo(payload: dict) -> None:
    click.echo(json.dumps(payload, indent=2, sort_keys=True, default=str))


def _state_path(state_file: Optional[Path], url: str) -> Path:
    return Path(state_file).expanduser() if state_file else default_state_file(url)


_url_option = click.option(
    "--url",
    envvar="SCITEX_HUB_UPTIME_URL",
    required=True,
    help="Public health URL to probe, e.g. https://scitex.ai/healthz/.",
)
_state_option = click.option(
    "--state-file",
    type=click.Path(dir_okay=False, path_type=Path),
    envvar="SCITEX_HUB_UPTIME_STATE_FILE",
    default=None,
    help="State JSON (default: ~/.scitex/hub/runtime/uptime/<url-slug>.json).",
)
_profile_option = click.option(
    "--profile",
    envvar="SCITEX_HUB_UPTIME_PROFILE",
    default=DEFAULT_PROFILE,
    show_default=True,
    help="scitex-notification sender profile for the notices.",
)
_json_option = click.option(
    "--json",
    "as_json",
    is_flag=True,
    help="Emit JSON (always on; accepted for uniformity).",
)


@click.group(
    "uptime",
    context_settings=_CONTEXT_SETTINGS,
    **spec_group_kwargs(
        summary="Off-host uptime probe for a hub deployment.",
        command_categories=[("Diagnostics", ["probe", "show", "report-failure"])],
        description=(
            "Probe the public health URL from another host, mail the ops "
            "profile on down / recovery / certificate expiry / probe gaps.",
        ),
        examples=(
            (
                "{prog} uptime probe --url https://scitex.ai/healthz/ --dry-run",
                "Probe once; send nothing, save nothing",
            ),
            (
                "{prog} uptime show --url https://scitex.ai/healthz/",
                "Is the probe itself alive?",
            ),
        ),
    ),
)
def uptime() -> None:
    """Off-host uptime probe for a hub deployment.

    \b
    Example:
        scitex-hub uptime probe --url https://scitex.ai/healthz/ --dry-run
        scitex-hub uptime show --url https://scitex.ai/healthz/
    """


@uptime.command("probe", context_settings=_CONTEXT_SETTINGS)
@_url_option
@_state_option
@_profile_option
@click.option(
    "--threshold",
    type=click.IntRange(min=1),
    default=3,
    show_default=True,
    help="Consecutive failures before the site is declared down.",
)
@click.option(
    "--interval",
    type=click.FloatRange(min=1),
    default=60.0,
    show_default=True,
    help="Timer cadence in seconds (for the probe-gap check).",
)
@click.option(
    "--timeout",
    "timeout_s",
    type=click.FloatRange(min=0.5),
    default=10.0,
    show_default=True,
    help="Per-request timeout in seconds.",
)
@click.option(
    "--tls-warn-days",
    type=click.FloatRange(min=0),
    default=14.0,
    show_default=True,
    help="Warn when the certificate expires in fewer days.",
)
@click.option(
    "--expect-status",
    type=int,
    default=200,
    show_default=True,
    help="The only HTTP status counted as healthy.",
)
@click.option(
    "--cafile",
    type=click.Path(exists=True, dir_okay=False),
    default=None,
    help="Extra CA bundle (private CA); default is the system store.",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Probe and decide; validate the mail profile but send and save nothing.",
)
@_json_option
@yes_flag()
def probe_cmd(
    url: str,
    state_file: Optional[Path],
    profile: str,
    threshold: int,
    interval: float,
    timeout_s: float,
    tls_warn_days: float,
    expect_status: int,
    cafile: Optional[str],
    dry_run: bool,
    as_json: bool,
    yes: bool,
) -> None:
    """Probe the URL once and mail only on a transition.

    Exit codes: 0 done (site up or down), 1 a notice could not be delivered
    (it is retried on the next run).

    \b
    Example:
        scitex-hub uptime probe --url https://scitex.ai/healthz/ --dry-run
        scitex-hub uptime probe --url https://scitex.ai/healthz/ --threshold 3
    """
    del as_json
    confirm_or_abort(f"Probe {url} and send notices?", yes=yes, dry_run=dry_run)
    outcome = run_once(
        url,
        _state_path(state_file, url),
        profile_sender(profile, dry_run=dry_run),
        config=Config(
            threshold=threshold, interval_s=interval, tls_warn_days=tls_warn_days
        ),
        timeout_s=timeout_s,
        expect_status=expect_status,
        cafile=cafile,
        dry_run=dry_run,
    )
    _echo(outcome.to_dict())
    if outcome.exit_code:
        click.echo(
            f"uptime probe: {len(outcome.failed)} notice(s) NOT delivered: "
            + "; ".join(f["error"] for f in outcome.failed),
            err=True,
        )
    sys.exit(outcome.exit_code)


@uptime.command("show", context_settings=_CONTEXT_SETTINGS)
@_url_option
@_state_option
@click.option(
    "--max-age",
    type=click.FloatRange(min=1),
    default=300.0,
    show_default=True,
    help="Seconds since the last run after which the probe counts as dead.",
)
@_json_option
def show_cmd(
    url: str, state_file: Optional[Path], max_age: float, as_json: bool
) -> None:
    """Show the probe's heartbeat and state; exit 1 when it is stale.

    \b
    Example:
        scitex-hub uptime show --url https://scitex.ai/healthz/
        scitex-hub uptime show --url https://scitex.ai/healthz/ --max-age 600
    """
    del as_json
    report = show_state(_state_path(state_file, url), max_age)
    _echo(report)
    sys.exit(0 if report["ok"] else 1)


@uptime.command("report-failure", context_settings=_CONTEXT_SETTINGS)
@click.option(
    "--unit",
    required=True,
    help="The systemd unit that failed (OnFailure passes %i / %n).",
)
@_profile_option
@click.option(
    "--dry-run",
    is_flag=True,
    help="Validate the mail profile; send nothing.",
)
@_json_option
@yes_flag()
def report_failure_cmd(
    unit: str, profile: str, dry_run: bool, as_json: bool, yes: bool
) -> None:
    """Mail that the probe unit itself failed (at most once per hour).

    \b
    Example:
        scitex-hub uptime report-failure --unit scitex-hub-uptime@prod.service
        scitex-hub uptime report-failure --unit scitex-hub-uptime@prod.service --dry-run
    """
    del as_json
    confirm_or_abort(f"Report failure of {unit}?", yes=yes, dry_run=dry_run)
    host = socket.gethostname()
    hour = int(time.time() // 3600)
    notice = Notice(
        kind="probe_failed",
        subject=f"[SciTeX] Uptime probe unit failed on {host}",
        body=(
            f"The off-host uptime probe unit {unit} failed on {host}.\n"
            "Until it runs again, site outages are NOT being observed.\n"
            f"Inspect: journalctl --user -u {unit} -n 50\n"
        ),
        key=f"probe-failed:{host}:{unit}:{hour}",
    )
    try:
        status = profile_sender(profile, dry_run=dry_run)(notice)
    except Exception as exc:  # noqa: BLE001 -- the exit code carries it
        _echo({"sent": False, "error": f"{type(exc).__name__}: {exc}"[:300]})
        sys.exit(1)
    _echo({"sent": True, "status": status, "unit": unit})


# EOF
