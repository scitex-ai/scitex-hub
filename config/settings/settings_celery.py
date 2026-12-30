#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: 2026-02-04
# File: config/settings/settings_celery.py
"""Celery configuration for SciTeX Hub async task queue."""

import os

from celery.schedules import crontab

# Celery broker and result backend.
#
# The broker MUST be a DEDICATED redis DB, NOT the shared
# SCITEX_HUB_REDIS_URL (which the cache + channel layer also read).
# Reusing that shared var caused a silent producer/consumer DB mismatch:
# SCITEX_HUB_REDIS_URL was set to redis://redis:6379/0 for the cache, which
# moved the celery PRODUCER (this Django app, via .delay()) onto DB 0 --
# while the celery_worker / celery_beat containers consume DB 1 (their
# compose command hardcodes --broker=redis://redis:6379/1). Every enqueued
# task (visitor-slot re-clean resets, etc.) landed in DB 0 where nothing
# consumed it and piled up unrun (861 stranded on staging), leaving the
# whole visitor pool permanently quarantined. Pinning celery to its own
# DB 1 -- matching the worker/beat -- is what makes .delay() actually run.
# See incident hub-visitor-pool-celery-broker-db-mismatch (2026-07-11).
#
# Dedicated override var; default DB 1 matches the worker/beat --broker.
#
# The worker and beat containers no longer pass --broker on their command
# line: they read this same setting, so producer and consumers cannot drift
# apart, and the Redis password (SCITEX_HUB_REDIS_PASSWORD, see _redis_auth)
# never has to appear in a process's argv.
from config.settings._redis_auth import authenticated_redis_url  # noqa: E402

CELERY_BROKER_URL = authenticated_redis_url(
    os.getenv("SCITEX_HUB_CELERY_BROKER_URL", "redis://redis:6379/1")
)
CELERY_RESULT_BACKEND = "django-db"
CELERY_CACHE_BACKEND = "django-cache"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = "UTC"
CELERY_TASK_TRACK_STARTED = True
CELERY_TASK_TIME_LIMIT = 30 * 60  # 30 minutes hard kill (SIGKILL) per task
# Soft limit fires SoftTimeLimitExceeded 5 minutes before hard kill so tasks
# get a window to clean up (close cursors, release locks). Without this, a
# stuck task burns the full 30 minutes before being killed (issue #151).
CELERY_TASK_SOFT_TIME_LIMIT = 25 * 60
# Ack after task finishes so a stuck task that gets killed (worker lost,
# OOM, SIGKILL on hard limit) is requeued instead of silently dropped.
CELERY_TASK_ACKS_LATE = True
# Reject tasks back to the broker when the worker process dies, so the
# next worker picks them up rather than the message being lost (issue #151).
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_RESULT_EXTENDED = True

# Test-mode eager execution
# ------------------------
# SCITEX_HUB_TEST_MODE=1 is what the CI test jobs set. It runs without a Redis
# broker, so .delay() raises kombu.exceptions.OperationalError. Run tasks
# inline instead of enqueuing. EAGER_PROPAGATES=True surfaces task exceptions
# to the caller — per project policy, errors must be loud (no silent
# fallback). In-memory broker keeps Celery's internal probes (canvas, etc.)
# from doing real network I/O at import time.
#
# This gate used to be spelled as a database-engine switch, borrowed as a
# proxy for "is this a test run". The engine half is gone (Postgres is now
# the only one — see settings_dev.py), so the flag was renamed to say what
# it actually selects. CI supplies a real postgres service AND this
# variable; the two are now independent.
if os.environ.get("SCITEX_HUB_TEST_MODE"):
    CELERY_TASK_ALWAYS_EAGER = True
    CELERY_TASK_EAGER_PROPAGATES = True
    CELERY_BROKER_URL = "memory://"

# A project creation's slow last step (the Minimal starter analysis) finishes
# in a thread after the user has landed, while the project shows "Preparing"
# (project_app.services.project_setup_background). Test runs keep it inline,
# like the eager tasks above, so a test sees the finished project.
PROJECT_SETUP_IN_BACKGROUND = not os.environ.get("SCITEX_HUB_TEST_MODE")

# Task routing to dedicated queues
CELERY_TASK_ROUTES = {
    "apps.workspace.writer_app.tasks.*": {"queue": "ai_queue"},
    "apps.workspace.scholar_app.tasks.*": {"queue": "search_queue"},
    "apps.workspace.console_app.tasks.*": {"queue": "compute_queue"},
}

# Fair scheduling: Rate limits per task
CELERY_TASK_ANNOTATIONS = {
    "apps.workspace.writer_app.tasks.ai_suggest": {"rate_limit": "10/m"},
    "apps.workspace.writer_app.tasks.ai_generate": {"rate_limit": "5/m"},
    "apps.workspace.scholar_app.tasks.search_papers": {"rate_limit": "30/m"},
    "apps.workspace.scholar_app.tasks.process_pdf": {"rate_limit": "20/m"},
}

# Worker configuration for fairness
CELERY_WORKER_PREFETCH_MULTIPLIER = 1  # One task at a time for fair scheduling
CELERY_WORKER_CONCURRENCY = 4  # Parallel workers
CELERY_WORKER_MAX_TASKS_PER_CHILD = (
    100  # Auto-restart after 100 tasks (prevents memory leaks)
)
CELERY_WORKER_MAX_MEMORY_PER_CHILD = (
    500_000  # Auto-restart if worker exceeds 500MB (KB units)
)

# Beat scheduler for periodic tasks
CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"

# Periodic task schedule
#
# Expiry MUST be spelled "expire_seconds" here, NOT celery's producer-side
# "expires" keyword: beat runs django_celery_beat's DatabaseScheduler (see
# CELERY_BEAT_SCHEDULER above), whose ModelEntry._unpack_options() maps ONLY
# expire_seconds onto the seeded PeriodicTask row — an "expires" key falls
# into **kwargs and is SILENTLY DISCARDED, so every periodic message ships
# immortal. That exact spelling let the default queue backlog to 50,199
# messages on prod (~6,000 copies of each minute-ly task ≈ 4 days), which
# starved the queue-liveness beacon, tripped the container healthcheck and
# put autoheal into a restart loop. See incident
# hub-default-queue-immortal-beat-backlog (2026-07-21); regression gate:
# tests/apps/public_app/test_beat_schedule_expiry.py.
CELERY_BEAT_SCHEDULE = {
    # NOTE: there is deliberately no server-status chart-render entry here.
    # It was removed on 2026-07-30 (operator decision) after measuring that it
    # dispatched 48 child tasks EVERY 60 SECONDS (8 metrics x 3 windows x 2
    # themes, ~69,120 matplotlib renders/day) and delivered NOTHING: the output
    # dir /app/data/charts was never a shared volume, so the worker wrote PNGs
    # into its own container filesystem while django read a different one — the
    # PNG endpoint answered 503 the whole time. The children also carried
    # expires=55 against a ~55-minute-deep queue, so most were discarded as
    # revoked before any worker reached them, while the dispatcher logged
    # "Dispatched 48" and succeeded every time. Charts are now drawn in the
    # browser from /api/server-metrics/series/. THIS FILE IS THE SSoT: the prod
    # PeriodicTask row was disabled by hand (enabled=False) on 2026-07-30, and
    # removing the entry here is what stops a future deploy from reseeding and
    # re-enabling it.
    # JupyterLab: re-cancel sessions whose cancel the host helper could not
    # confirm (rows left "stopping"; review M1) and stop idle sessions.
    # Guest access: sweep expired time-boxed project memberships.
    # Remote MCP connectors: delete self-registered OAuth clients unused for
    # OAUTH_CONNECTORS["unused_days"] (auth_app.oauth_connectors).
    "expire-unused-connector-clients": {
        "task": "apps.infra.auth_app.tasks.expire_unused_connector_clients",
        "schedule": 86400.0,
        "options": {"expire_seconds": 3600},
    },
    # Sessions persist in django_session (cached_db engine); delete expired
    # rows daily at 18:00 UTC = 03:00 JST (manage.py clearsessions).
    "clear-expired-sessions": {
        "task": "apps.infra.auth_app.tasks.clear_expired_sessions",
        "schedule": crontab(hour=18, minute=0),
        "options": {"expire_seconds": 3_300},
    },
    # Login history: kept for one year, as the privacy policy says
    # (LOGIN_HISTORY_DAYS, settings_auth.py).
    "forget-old-logins": {
        "task": "apps.infra.auth_app.tasks.forget_old_logins",
        "schedule": crontab(hour=18, minute=40),
        "options": {"expire_seconds": 3_300},
    },
    "expire-guest-access": {
        "task": "apps.infra.project_app.tasks.expire_guest_access",
        "schedule": 3600.0,
        "options": {"expire_seconds": 3000},
    },
    # New and changed project files go through our own ClamAV server. Does
    # nothing unless SCITEX_HUB_FILE_SCAN_ENABLED (services.file_scan).
    "scan-project-files": {
        "task": "apps.infra.project_app.tasks.scan_project_files",
        "schedule": 600.0,
        "options": {"expire_seconds": 590},
    },
    # What "Start over, keep my sources" took is deleted after 30 days, also
    # while the feature is off (project_app.services.start_over).
    "delete-expired-start-overs": {
        "task": "apps.infra.project_app.tasks.delete_expired_start_overs",
        "schedule": crontab(hour=18, minute=40),
        "options": {"expire_seconds": 3_300},
    },
    "jupyter-service-maintenance": {
        "task": "apps.workspace.console_app.tasks.jupyter_service_maintenance",
        "schedule": 120.0,
        "options": {"expire_seconds": 110},
    },
    # Check site health every 1 minute and notify on failures
    "check-site-health": {
        "task": "apps.infra.public_app.tasks.check_site_health",
        "schedule": 60.0,  # Every 1 minute
        "options": {
            "expire_seconds": 55,  # Expire after 55 seconds if not started
        },
    },
    # Check for request flood patterns every 1 minute
    "check-request-flood": {
        "task": "apps.infra.public_app.tasks.check_request_flood",
        "schedule": 60.0,  # Every 1 minute
        "options": {
            "expire_seconds": 55,  # Expire after 55 seconds if not started
        },
    },
    # Check every minute. The shared cache limits GitHub reads to one batch
    # per five minutes across the worker and all landing-page requests.
    "refresh-landing-github-counts": {
        "task": "apps.infra.public_app.tasks.refresh_landing_github_counts",
        "schedule": 60.0,
        "options": {"expire_seconds": 55},
    },
    # Warm /status page cache every 1 minute so user-facing visitors
    # never hit the ~17s cold path (scitex-orochi#82).
    "warm-public-status-cache": {
        "task": "apps.infra.public_app.tasks.warm_public_status_cache",
        "schedule": 60.0,  # Every 1 minute
        "options": {
            "expire_seconds": 55,
        },
    },
    # Collect server metrics every 1 minute. Owned HERE, by settings, not by
    # a hand-made PeriodicTask row: prod ran this minute-ly ONLY via an
    # unmanaged DB row that no settings file declared (SSoT violation
    # surfaced by the 2026-07-21 backlog incident). settings_dev.py
    # overrides the cadence to 10s for development.
    "collect-server-metrics": {
        "task": "apps.infra.public_app.tasks.collect_server_metrics",
        "schedule": 60.0,  # Every 1 minute
        "options": {
            "expire_seconds": 55,  # Expire after 55 seconds if not started
        },
    },
    # Spend controls (apps/infra/spend_app): alerts at 50/80/100 % of the
    # monthly cap, the running-work grace window and stop, and failed-payment
    # reminders / restriction. Active accounts every 5 min, everyone hourly.
    "spend-sweep-active": {
        "task": "apps.infra.spend_app.tasks.sweep_active_spend",
        "schedule": 300.0,
        "options": {"expire_seconds": 290},
    },
    "spend-sweep-all": {
        "task": "apps.infra.spend_app.tasks.sweep_all_spend",
        "schedule": 3600.0,  # stx-allow: STX-NL001
        "options": {"expire_seconds": 3300},  # stx-allow: STX-NL001
    },
    # Mails about keys found in a project that could not be sent at once
    # (apps/infra/project_app/services/key_mail.py).
    "tell-owners-of-keys": {
        "task": "apps.infra.project_app.tasks.tell_owners_of_keys",
        "schedule": 3600.0,  # stx-allow: STX-NL001
        "options": {"expire_seconds": 3300},  # stx-allow: STX-NL001
    },
    # Mail delivery probe (scitex-hub#1234 follow-up): connect + STARTTLS +
    # login, sends nothing, records a MailDeliveryAttempt row and logs CRITICAL
    # when refused. A refused SMTP login silently blocked every sign-up
    # verification from 2026-08 to 2026-11; hourly bounds that to one hour.
    "probe-mail-delivery": {
        "task": "apps.infra.auth_app.tasks.probe_mail_delivery",
        "schedule": 3600.0,  # stx-allow: STX-NL001
        "options": {"expire_seconds": 3300},  # stx-allow: STX-NL001
    },
    # Error store (apps/infra/errors_app): the daily digest to ADMINS at
    # 23:00 UTC = 08:00 JST (skipped when there is nothing to report), and the
    # 90-day retention purge (ERRORS_RETENTION_DAYS).
    "errors-daily-digest": {
        "task": "apps.infra.errors_app.tasks.send_error_digest",
        "schedule": crontab(hour=23, minute=0),
        "options": {"expire_seconds": 3_300},
    },
    "errors-retention-purge": {
        "task": "apps.infra.errors_app.tasks.purge_old_errors_task",
        "schedule": crontab(hour=19, minute=30),
        "options": {"expire_seconds": 3_300},
    },
    # Notifications on devices (apps/infra/push_app): forget old announcements.
    "tidy-push-announcements": {
        "task": "apps.infra.push_app.tasks.tidy_announcements",
        "schedule": crontab(hour=18, minute=20),
        "options": {"expire_seconds": 3_300},
    },
    # End-to-end queue-liveness beacons — the watchdog for wedged workers.
    #
    # Prod workers intermittently stop dispatching while every control-plane
    # probe stays green (measured 2026-07-14 / 2026-07-17: full `inspect
    # reserved` window with time_start=None, empty `inspect active`, redis
    # ping fine). Each beacon is routed ONTO the watched queue (`options.queue`
    # → PeriodicTask.queue via django_celery_beat) and stamps
    # `scitex:liveness:<queue>` at EXECUTION time; the container healthcheck
    # (deployment/docker/common/scripts/check_queue_liveness.sh) fails when
    # the stamp is missing or older than its budget (600s).
    #
    # Seeding: prod beat runs django_celery_beat's DatabaseScheduler, whose
    # setup_schedule() upserts every entry here into a PeriodicTask row by
    # name (update_or_create) at each beat boot — same idempotent mechanism
    # that seeds all the entries above; no data migration needed.
    #
    # Deliberately NO expiry (no expire_seconds), unlike the entries above:
    # a LATE beacon still proves the worker dispatches (it stamps execution
    # time), whereas expiring beacons on a merely-slow queue would silently
    # shrink the healthcheck's 600s budget to this 120s interval and restart
    # busy-but-healthy workers.
    "queue-liveness-beacon-celery": {
        "task": "apps.infra.public_app.tasks.queue_liveness_beacon",
        "schedule": 120.0,  # Every 2 minutes
        "args": ["celery"],
        "options": {"queue": "celery"},
    },
}

# Requests on the keeper's approval page, announced on the administrators'
# devices. Only with SCITEX_HUB_KEEPER_NOTIFY_ENABLED: each run may open an SSH
# login on the keeper host. The task checks the setting again, because beat
# keeps the PeriodicTask row of an entry that was here once.
from config.settings.settings_push import (  # noqa: E402
    KEEPER_NOTIFY_ENABLED,
    KEEPER_NOTIFY_INTERVAL_SECONDS,
)

if KEEPER_NOTIFY_ENABLED:
    CELERY_BEAT_SCHEDULE["announce-keeper-requests"] = {
        "task": "apps.infra.push_app.tasks.announce_keeper_requests",
        "schedule": float(KEEPER_NOTIFY_INTERVAL_SECONDS),
        "options": {"expire_seconds": KEEPER_NOTIFY_INTERVAL_SECONDS - 5},
    }

# EOF
