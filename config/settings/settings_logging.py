#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: 2026-07-10
# File: config/settings/settings_logging.py
"""Logging configuration for SciTeX Hub."""

import os
from pathlib import Path

from scitex_config._ecosystem import local_state

# Get BASE_DIR from parent - this will be set by the importing module
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# LOG_DIR: hub-wide (NOT per-visitor-project) operational runtime state for
# this Django/Celery process. Resolved via the ecosystem's canonical
# runtime-state-db-layout convention (scitex-dev skill
# general/01_ecosystem/12_local-state-resolution.md +
# 13_runtime-state-db-layout.md): logs are RUNTIME-nature data, so they
# resolve through ``local_state.runtime_path()`` rather than a hand-rolled
# precedence walk (PS-182 forbids the latter). This is deliberately NOT
# the same pattern as the per-visitor ``.scitex/writer`` / ``.scitex/scholar``
# paths (those live under each visitor's own project directory under
# USER_DATA_ROOT) -- server-process logs belong to the hub deployment
# itself, not to any one visitor's project.
#
# ``runtime_path("hub", "logs")`` resolves to
# ``<repo-root>/.scitex/hub/runtime/logs`` when this checkout is a git
# repo with ``.scitex/hub/`` present (dev: repo bind-mounted into /app,
# .git included), else falls back to ``$SCITEX_DIR/hub/runtime/logs``
# (prod/staging: SCITEX_DIR=/app/.scitex is set explicitly in
# docker-compose.yml, so this resolves to the SAME physical path -- a
# persistent named Docker volume that root-init.sh creates + chowns
# unconditionally on every boot). Either way, the directory is also
# created lazily by ``runtime_path()`` itself, so a fallback default can
# never again silently point at a directory nothing prepared. See
# incident hub-prod-outage-celery-log-permission (2026-07-09/10).
#
# SCITEX_HUB_LOG_DIR remains a legitimate operator override (e.g. to
# redirect logs to a different mount); only the *default* changed.
_log_dir_override = os.environ.get("SCITEX_HUB_LOG_DIR")
LOG_DIR = (
    Path(_log_dir_override)
    if _log_dir_override
    else local_state.runtime_path("hub", "logs")
)
LOG_DIR.mkdir(parents=True, exist_ok=True)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "{levelname} {asctime} {module} {process:d} {thread:d} {message}",
            "style": "{",
        },
        "simple": {
            "format": "{levelname} {message}",
            "style": "{",
        },
        "standard": {
            "format": "{asctime} [{levelname}] {name}: {message}",
            "style": "{",
        },
    },
    "filters": {
        "require_debug_true": {
            "()": "django.utils.log.RequireDebugTrue",
        },
        "require_debug_false": {
            "()": "django.utils.log.RequireDebugFalse",
        },
    },
    "handlers": {
        "console": {
            "level": "INFO",
            "filters": ["require_debug_true"],
            "class": "logging.StreamHandler",
            "formatter": "standard",
        },
        # THE OPERATOR NOTIFICATION RAIL. Every logger below that can carry an
        # operational failure attaches this, so a failure reaches a person and
        # not only a rotating file nobody opens. (Until 2026-08-15 the rail was
        # defined and referenced by NO logger, which is why the visitor pool
        # sat 14/16 quarantined for four days.)
        #
        # Since 2026-12-04 the rail is the hub's own error store
        # (apps/infra/errors_app), not django's AdminEmailHandler: one mail per
        # error had become 289 identical mails an hour. Errors are scrubbed,
        # fingerprinted and grouped in the DB (staff page /staff/errors/), and
        # ADMINS get mail only for a NEW group or a REGRESSION, plus a daily
        # digest. No debug filter: storing is harmless on a developer machine,
        # and whether a machine MAILS has one gate, ERRORS_NOTIFY_ENABLED
        # (default: not DEBUG). If the store itself cannot be written, one
        # "error store degraded" mail per window goes out through
        # SuppressRepeatedErrors (window shared through the default cache).
        "error_store": {
            "level": "ERROR",
            "class": "apps.infra.errors_app.handler.ErrorStoreHandler",
            "degraded_mail_window_seconds": int(
                os.getenv("SCITEX_HUB_ADMIN_MAIL_REPEAT_WINDOW_SECONDS", "3600")
                or "3600"
            ),
            "cache_alias": "default",
        },
        "null": {
            "class": "logging.NullHandler",
        },
        # Django app logs
        "django_file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOG_DIR / "django.log"),
            "maxBytes": 5242880,  # 5MB
            "backupCount": 5,
            "formatter": "standard",
            "level": "INFO",
        },
        # Celery task logs
        "celery_file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOG_DIR / "celery.log"),
            "maxBytes": 5242880,  # 5MB
            "backupCount": 5,
            "formatter": "standard",
            "level": "INFO",
        },
        # SLURM job logs
        "slurm_file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOG_DIR / "slurm.log"),
            "maxBytes": 5242880,  # 5MB
            "backupCount": 3,
            "formatter": "standard",
            "level": "INFO",
        },
        # Git operations logs
        "git_file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOG_DIR / "git.log"),
            "maxBytes": 5242880,  # 5MB
            "backupCount": 3,
            "formatter": "standard",
            "level": "INFO",
        },
        # Error logs (all errors)
        "error_file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOG_DIR / "errors.log"),
            "maxBytes": 5242880,  # 5MB
            "backupCount": 5,
            "formatter": "standard",
            "level": "ERROR",
        },
        # App-specific logs
        "writer_app_file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOG_DIR / "writer_app.log"),
            "maxBytes": 5242880,
            "backupCount": 3,
            "formatter": "standard",
            "level": "DEBUG",
        },
        "scholar_app_file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOG_DIR / "scholar_app.log"),
            "maxBytes": 5242880,
            "backupCount": 3,
            "formatter": "standard",
            "level": "DEBUG",
        },
        "console_app_file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOG_DIR / "console_app.log"),
            "maxBytes": 5242880,
            "backupCount": 3,
            "formatter": "standard",
            "level": "DEBUG",
        },
        "project_app_file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOG_DIR / "project_app.log"),
            "maxBytes": 5242880,
            "backupCount": 3,
            "formatter": "standard",
            "level": "DEBUG",
        },
    },
    "loggers": {
        # Django framework
        "django": {
            "handlers": ["django_file", "console", "error_store"],
            "level": "INFO",
            "propagate": False,
        },
        "django.request": {
            "handlers": ["django_file", "error_file", "error_store"],
            "level": "INFO",
            "propagate": False,
        },
        "django.security": {
            "handlers": ["error_file", "error_store"],
            "level": "ERROR",
            "propagate": False,
        },
        # Celery tasks
        "celery": {
            "handlers": ["celery_file", "console", "error_store"],
            "level": "INFO",
            "propagate": False,
        },
        "celery.task": {
            "handlers": ["celery_file", "error_store"],
            "level": "INFO",
            "propagate": False,
        },
        # SLURM jobs
        "scitex.slurm": {
            "handlers": ["slurm_file", "console", "error_store"],
            "level": "INFO",
            "propagate": False,
        },
        # Git operations
        "scitex.git": {
            "handlers": ["git_file", "error_store"],
            "level": "INFO",
            "propagate": False,
        },
        # SciTeX app (general)
        "scitex": {
            "handlers": ["django_file", "console", "error_store"],
            "level": "INFO",
            "propagate": False,
        },
        # All errors
        "scitex.errors": {
            "handlers": ["error_file", "console", "error_store"],
            "level": "ERROR",
            "propagate": False,
        },
        # App-specific loggers. These sit at DEBUG so their files stay
        # detailed; error_store is itself level ERROR, so only failures leave
        # the machine. apps.infra.project_app carries the visitor-pool and
        # template-clone path whose four-day silent failure motivated this.
        "apps.workspace.writer_app": {
            "handlers": ["writer_app_file", "console", "error_store"],
            "level": "DEBUG",
            "propagate": False,
        },
        "apps.workspace.scholar_app": {
            "handlers": ["scholar_app_file", "console", "error_store"],
            "level": "DEBUG",
            "propagate": False,
        },
        "apps.workspace.console_app": {
            "handlers": ["console_app_file", "console", "error_store"],
            "level": "DEBUG",
            "propagate": False,
        },
        "apps.infra.project_app": {
            "handlers": ["project_app_file", "console", "error_store"],
            "level": "DEBUG",
            "propagate": False,
        },
        # The AI pane (and the rest of llm_app). Under root alone its
        # warnings reached no stream: root's handlers start at ERROR, so a
        # provider refusing a request ("assistant provider ... answered 413
        # ...", transport._provider_error) was logged nowhere (dev,
        # 2026-12-22). WARNING and up go to the container log; errors keep
        # root's errors.log and the rail.
        "apps.infra.llm_app": {
            # Level unset: it follows root (WARNING), and it propagates, so
            # errors.log and the rail still come from root's handlers and a
            # test's caplog still sees every record.
            "handlers": ["console"],
        },
    },
    # Root catches every logger nobody enumerated -- e.g. apps.infra.spend_app,
    # which propagates. It is on the rail now that the rail groups instead of
    # mailing: an unbounded message set costs a counter per group, the
    # new-group cap bounds the table, and only new groups mail (capped/hour).
    "root": {
        "handlers": ["error_file", "error_store"],
        "level": "WARNING",
    },
}

# Secret scrubbing for EVERY handler (console, rotating files, error store).
# WARNING+ records are rewritten in place before any handler formats them --
# message, traceback and stack -- so stderr and errors.log never carry raw
# secrets: those files get shipped, copied and read by agents. Records below
# WARNING are untouched (no regex cost on INFO/DEBUG volume). Environment
# modules get the same treatment from _logging_merge.merge_logging, and
# check_logging_wiring refuses any handler without it. Kept self-contained
# (no import) because tests load this module by path.
LOGGING["filters"]["scrub_secrets"] = {
    "()": "apps.infra.errors_app.scrub.ScrubSecretsFilter",
    "min_level": "WARNING",
}
for _handler in LOGGING["handlers"].values():
    _handler.setdefault("filters", [])
    if "scrub_secrets" not in _handler["filters"]:
        _handler["filters"].insert(0, "scrub_secrets")

# EOF
