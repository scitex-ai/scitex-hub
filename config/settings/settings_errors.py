#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: config/settings/settings_errors.py
"""Error store (apps/infra/errors_app): limits, retention, notifications.

Star-imported by settings_shared. Every value has an env override so a
deployment can tune it without a code change. Design note:
GITIGNORED/design/hub-error-aggregation-20261204.md.
"""

import os


def _int(key: str, default: int) -> int:
    return int(os.getenv(key, str(default)) or default)


# Master switch for capture. On in every deployment; tests/conftest.py turns it
# off so expected errors logged by the suite do not leak committed rows from
# the asynchronous writer across tests.
ERRORS_STORE_ENABLED = os.getenv(
    "SCITEX_HUB_ERRORS_STORE_ENABLED", "1"
).strip().lower() in (
    "1",
    "true",
    "yes",
)
# Events and groups older than this are deleted daily (operator: 90 days).
ERRORS_RETENTION_DAYS = _int("SCITEX_HUB_ERRORS_RETENTION_DAYS", 90)
# Storm protection (see apps/infra/errors_app/ingest.py).
ERRORS_NEW_GROUPS_PER_HOUR = _int("SCITEX_HUB_ERRORS_NEW_GROUPS_PER_HOUR", 200)
ERRORS_SAMPLE_INTERVAL_SECONDS = _int("SCITEX_HUB_ERRORS_SAMPLE_INTERVAL_SECONDS", 60)
ERRORS_SAMPLES_PER_GROUP = _int("SCITEX_HUB_ERRORS_SAMPLES_PER_GROUP", 50)
ERRORS_USERS_PER_GROUP = _int("SCITEX_HUB_ERRORS_USERS_PER_GROUP", 10_000)
# Immediate mails (new group / regression) per hour across all processes;
# the rest appear in the daily digest.
ERRORS_NOTIFY_PER_HOUR = _int("SCITEX_HUB_ERRORS_NOTIFY_PER_HOUR", 20)
# ERRORS_NOTIFY_ENABLED is deliberately NOT set here: unset, it follows
# ``not DEBUG`` at call time (the single gate require_debug_false gave the old
# mail_admins rail). Set SCITEX_HUB_ERRORS_NOTIFY_ENABLED=0/1 to force it.
_notify_override = os.getenv("SCITEX_HUB_ERRORS_NOTIFY_ENABLED")
if _notify_override is not None:
    ERRORS_NOTIFY_ENABLED = _notify_override.strip().lower() in ("1", "true", "yes")

# EOF
