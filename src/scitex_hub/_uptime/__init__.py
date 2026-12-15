#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: src/scitex_hub/_uptime/__init__.py

"""Off-host uptime probe for a SciTeX Hub deployment.

Runs on a host other than the hub (a ``systemd --user`` timer, see
``deployment/host-setup/systemd/scitex-hub-uptime@.service``), GETs the
public health URL every minute, mails the ops inbox after N consecutive
misses, once on recovery, once when the certificate nears expiry, and
once when the probe itself was not running for a while.

CLI: ``scitex-hub uptime check|show|report-failure``.
"""

from ._decide import Config, Notice, UptimeState, decide, revert
from ._probe import ProbeResult, probe
from ._run import (
    DEFAULT_PROFILE,
    RunOutcome,
    default_state_file,
    profile_sender,
    run_once,
    show_state,
)

__all__ = [
    "Config",
    "DEFAULT_PROFILE",
    "Notice",
    "ProbeResult",
    "RunOutcome",
    "UptimeState",
    "decide",
    "default_state_file",
    "probe",
    "profile_sender",
    "revert",
    "run_once",
    "show_state",
]

# EOF
