#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: /home/ywatanabe/proj/scitex-hub/config/settings/settings_prod.py
# ----------------------------------------
from __future__ import annotations

import os
from urllib.parse import urlparse

__FILE__ = "./config/settings/settings_prod.py"
__DIR__ = os.path.dirname(__FILE__)
# ----------------------------------------

"""
Production settings for SciTeX Hub project.
Optimized for deployment with Cloudflare Tunnel.
"""

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

from config import branding
from config._env import (
    getenv_with_legacy_alias as _getenv_alias,
)
from config._env import (
    require_env_with_legacy_alias as _require_env_alias,
)

from ._known_passwords import is_known
from ._logging_merge import merge_logging
from .settings_shared import *

# Environment identity -- unmarked tab title ("<App> — SciTeX") and the NAVY
# favicon: the official product look. Literal: settings_prod IS production.
SCITEX_ENV = branding.ENV_PRODUCTION

# ---------------------------------------
# Env
# ---------------------------------------
try:
    load_dotenv(os.path.join(BASE_DIR, ".env"))
except Exception as e:
    print(f"Error loading .env: {e}")

# ---------------------------------------
# Security
# ---------------------------------------
_PRODUCTION_CREDENTIAL_PLACEHOLDERS = frozenset(
    {
        "CHANGE_ME",
        "CHANGEME",
        "CHANGE_THIS_IN_PROD",
        "CHANGE-THIS-DATABASE-PASSWORD-FOR-PROD",
        "your-gitea-token-here",
        "replace-me",
    }
)  # pragma: allowlist secret


def _require_production_credential(name):
    """Require a chosen value without ever including that value in errors."""
    value = _require_env_alias(name)
    placeholders = {item.casefold() for item in _PRODUCTION_CREDENTIAL_PLACEHOLDERS}
    if value.strip().casefold() in placeholders or is_known(value):
        raise ImproperlyConfigured(f"{name} contains a shipped placeholder")
    return value


# Never on in production. It used to read a generic DEBUG env var, so any
# stray DEBUG=1 in a shared env file would have exposed tracebacks and
# settings to the public; troubleshoot from logs instead.
DEBUG = False

# Developer endpoints (/dev/) are never mounted in production. Refuse to start
# rather than silently ignore an environment that asks for them.
if DEV_TOOLS_ENABLED:
    raise ImproperlyConfigured(
        "SCITEX_HUB_DEV_TOOLS_ENABLED must not be set in production settings"
    )
DEV_TOOLS_ENABLED = False

# ---------------------------------------
# SciTeX Settings
# ---------------------------------------
# Use 'main' branch for writer template in production
SCITEX_WRITER_TEMPLATE_BRANCH = os.getenv("SCITEX_WRITER_TEMPLATE_BRANCH", "main")
SCITEX_WRITER_TEMPLATE_TAG = os.getenv("SCITEX_WRITER_TEMPLATE_TAG", None)

# Fail-loud if SECRET_KEY is unset under BOTH canonical and legacy aliases.
# Honors SCITEX_CLOUD_DJANGO_SECRET_KEY (ADR-0001 legacy) with a
# DeprecationWarning when used.
SECRET_KEY = _require_production_credential("SCITEX_HUB_DJANGO_SECRET_KEY")

ALLOWED_HOSTS = _getenv_alias("SCITEX_HUB_ALLOWED_HOSTS", "127.0.0.1,localhost").split(
    ","
)
# Allow internal Docker container-to-container OAuth2 requests
ALLOWED_HOSTS += ["scitex-hub-prod-django-1"]
# The A2A protocol surface (apps/infra/a2a_app) is served on a2a.<site domain>:
# nginx_prod.conf routes that subdomain to this Django. Derived from the site
# URL so no host .env has to repeat it -- prod's env listed only the apex, and
# every request to https://a2a.scitex.ai/ was a 400 DisallowedHost
# (2026-11-27). A deployment without SCITEX_HUB_SITE_URL gets no A2A host.
_SITE_HOST = urlparse(_getenv_alias("SCITEX_HUB_SITE_URL", "")).hostname or ""
if _SITE_HOST and _SITE_HOST not in ("localhost", "127.0.0.1"):
    A2A_HOST = f"a2a.{_SITE_HOST.removeprefix('www.')}"
    ALLOWED_HOSTS.append(A2A_HOST)

SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_PRELOAD = True
SECURE_REDIRECT_EXEMPT = []

# TLS ends at Cloudflare; the tunnel reaches nginx/Django over plain HTTP.
# Django's SECURE_SSL_REDIRECT stays OFF on purpose: it would redirect every
# request not proven https, including internal callers (http://django:8000
# from gitea webhooks, health checks, container-to-container OAuth). The
# visitor-facing redirect is EdgeHttpsRedirectMiddleware (edge scheme "http"
# only) plus the same rule in nginx_prod.conf. See settings_security_headers.
SECURE_SSL_REDIRECT = False
EDGE_HTTPS_REDIRECT = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
X_FRAME_OPTIONS = "SAMEORIGIN"  # Allow same-site iframes (needed for PDF viewer)
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

# ---------------------------------------
# Cookie
# ---------------------------------------
SESSION_COOKIE_SECURE = (
    _getenv_alias("SCITEX_HUB_FORCE_HTTPS_COOKIES", "true").lower() == "true"
)
CSRF_COOKIE_SECURE = (
    _getenv_alias("SCITEX_HUB_FORCE_HTTPS_COOKIES", "true").lower() == "true"
)
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True

# ---------------------------------------
# Database
# ---------------------------------------
# PostgreSQL only. An env flag used to point production at a local
# file-backed engine; it was removed on 2026-08-29 with the rest of the
# fleet's embedded databases. It was reachable through the ADR-0001 legacy
# SCITEX_CLOUD_* alias as well, so a stale environment could silently
# demote production onto a single-file store. There is no fallback now,
# by design.
#
# The two branches below are NOT a fallback chain -- they are two spellings of
# the same PostgreSQL connection, kept apart because the deployment files use
# two variable families. Neither branch has a default password, and neither can
# be reached without one. See the raise below.

#: Passwords that are shipped as examples and must never authenticate. Held in
#: one place so a stale .env carrying either is rejected identically wherever it
#: is read; a placeholder honoured on one path and refused on another is how a
#: deployment ends up believing it is configured.
_DB_PASSWORD_PLACEHOLDERS = _PRODUCTION_CREDENTIAL_PLACEHOLDERS

DB_PASSWORD = _getenv_alias("SCITEX_HUB_DB_PASSWORD")

_DB_PASSWORD_IS_CHOSEN = (
    DB_PASSWORD
    and not is_known(DB_PASSWORD)
    and DB_PASSWORD.strip().casefold()
    not in {item.casefold() for item in _DB_PASSWORD_PLACEHOLDERS}
)
if _DB_PASSWORD_IS_CHOSEN:
    # Remote PostgreSQL via PgBouncer (for production deployment)
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": _getenv_alias("SCITEX_HUB_DB_NAME", "scitex_hub_prod"),
            "USER": _getenv_alias("SCITEX_HUB_DB_USER", "scitex_prod"),
            "PASSWORD": DB_PASSWORD,
            # Connect via PgBouncer for connection pooling
            "HOST": _getenv_alias("SCITEX_HUB_DB_HOST", "pgbouncer"),
            "PORT": _getenv_alias("SCITEX_HUB_DB_PORT", "6432"),
            # ATOMIC_REQUESTS disabled: incompatible with ASGI (Daphne)
            # + PgBouncer transaction pooling.  Middleware and views run
            # in different threads under ASGI, so a dirty connection in
            # one thread cascades "transaction aborted" errors to the
            # view's atomic wrapper.  Views needing transactions should
            # use @transaction.atomic explicitly.
            "ATOMIC_REQUESTS": False,
            # CONN_MAX_AGE=0: Let PgBouncer handle connection pooling
            # This closes Django connections after each request, allowing
            # PgBouncer to efficiently manage the actual PostgreSQL connections
            "CONN_MAX_AGE": 0,
            "CONN_HEALTH_CHECKS": True,  # Django 4.1+ connection health checks
            # Disable server-side cursors (incompatible with PgBouncer transaction pooling)
            "DISABLE_SERVER_SIDE_CURSORS": True,
            "OPTIONS": {
                "connect_timeout": 10,
                "options": "-c statement_timeout=30000",
            },
        }
    }
else:
    # The SCITEX_HUB_POSTGRES_* family (docker-compose via PgBouncer). This is
    # the branch the live deployment takes.
    #
    # NO DEFAULT PASSWORD. Until 2026-08-30 this read
    #     _getenv_alias("SCITEX_HUB_POSTGRES_PASSWORD", "CHANGE_THIS_IN_PROD")
    # so a production container with neither password variable set started
    # cleanly and authenticated with a placeholder string. That is the same
    # defect ADR-0004 removed, wearing a different hat: a default that points
    # at nothing. It moved the failure from
    # startup -- where it is one line in the boot log and names its own cause
    # -- to the first query of the first request, where it surfaces as an
    # authentication error with no indication that nobody ever configured a
    # password. Startup is the only place this can be reported honestly, so
    # it is reported here.
    POSTGRES_PASSWORD = _getenv_alias("SCITEX_HUB_POSTGRES_PASSWORD")
    if (
        not POSTGRES_PASSWORD
        or is_known(POSTGRES_PASSWORD)
        or POSTGRES_PASSWORD.strip().casefold()
        in {item.casefold() for item in _DB_PASSWORD_PLACEHOLDERS}
    ):
        raise ImproperlyConfigured(
            "The production database password is not configured, so there is "
            "no database to connect to.\n"
            "\n"
            "Set exactly one of these in deployment/docker/envs/.env.prod:\n"
            "\n"
            "  SCITEX_HUB_POSTGRES_PASSWORD  -- with SCITEX_HUB_POSTGRES_DB "
            "and SCITEX_HUB_POSTGRES_USER\n"
            "  SCITEX_HUB_DB_PASSWORD        -- with SCITEX_HUB_DB_NAME and "
            "SCITEX_HUB_DB_USER\n"
            "\n"
            "Both are currently unset, or hold a default password or one of the shipped "
            f"placeholders {sorted(_DB_PASSWORD_PLACEHOLDERS)!r}. These are "
            "rejected exactly as if unset -- a placeholder that authenticates "
            "is a credential nobody chose.\n"
            "\n"
            "There is deliberately NO default and NO alternate path. "
            "PostgreSQL is the only database engine (docs/adr/"
            "0004-postgresql-is-the-only-database-engine.md); an unconfigured "
            "production must refuse to start rather than degrade to something "
            "that accepts writes and reaches nobody."
        )
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": _getenv_alias("SCITEX_HUB_POSTGRES_DB", "scitex_hub_prod"),
            "USER": _getenv_alias("SCITEX_HUB_POSTGRES_USER", "scitex_prod"),
            "PASSWORD": POSTGRES_PASSWORD,
            # Connect via PgBouncer for connection pooling
            "HOST": _getenv_alias("SCITEX_HUB_DB_HOST", "pgbouncer"),
            "PORT": _getenv_alias("SCITEX_HUB_DB_PORT", "6432"),
            "ATOMIC_REQUESTS": False,
            "CONN_MAX_AGE": 0,
            "CONN_HEALTH_CHECKS": True,
            "DISABLE_SERVER_SIDE_CURSORS": True,
        }
    }

# ADMINS / MANAGERS moved to settings_shared (now settings_email, which it
# star-imports) on 2026-08-15 so that every
# non-dev environment inherits the same recipients. Defining them only here
# left staging with the empty default, i.e. an error-mail handler wired to
# nobody.

# ---------------------------------------
# Integration
# ---------------------------------------
# Gitea - Always enabled (core feature)
GITEA_URL = _getenv_alias("SCITEX_HUB_GITEA_URL", "https://git.scitex.ai")
GITEA_API_URL = _getenv_alias(
    "SCITEX_HUB_GITEA_API_URL", "https://git.scitex.ai/api/v1"
)
GITEA_TOKEN = _require_production_credential("SCITEX_HUB_GITEA_TOKEN")
GITEA_INTEGRATION_ENABLED = True  # Core feature, always enabled

# Gitea Clone URLs (for user-facing clone button)
SCITEX_HUB_GITEA_URL = _getenv_alias("SCITEX_HUB_GITEA_URL", "https://git.scitex.ai")
SCITEX_HUB_GIT_DOMAIN = _getenv_alias("SCITEX_HUB_GIT_DOMAIN", "git.scitex.ai")
SCITEX_HUB_GITEA_SSH_PORT = require_env("SCITEX_HUB_GITEA_SSH_PORT")

# ---------------------------------------
# Logging
# ---------------------------------------
LOGGING = merge_logging(
    LOGGING,
    {
        "handlers": {
            # Production-specific handlers. The base's handlers are kept by the
            # merge; only the entries named here are added or replaced.
            # REDEFINES the base's "console", which is filtered by
            # require_debug_true and therefore CANNOT EMIT here (DEBUG is False
            # in every deployed environment). It is attached to seven loggers
            # -- celery, scitex.slurm, scitex.errors and all four app loggers --
            # so every one of them was routing records into a handler that
            # could not fire. Measured on the running prod container
            # 2026-08-23; `docker logs` carried only the ASGI access log.
            #
            # In a container, stdout IS the observability surface. Writing only
            # to a RotatingFileHandler inside an ephemeral filesystem is the
            # same defect this file documents for mail_admins one handler up:
            # "the error WAS logged, to errors.log, and nowhere else."
            #
            # require_debug_FALSE rather than no filter, so the entry states
            # the environment it is for instead of merely omitting a condition.
            # The base keeps its debug-gated console for developer machines,
            # where runserver already prints and a second stream would double.
            "console": {
                "level": "INFO",
                "filters": ["require_debug_false"],
                "class": "logging.StreamHandler",
                "formatter": "verbose",
            },
            "file_app": {
                "level": "INFO",
                "class": "logging.handlers.RotatingFileHandler",
                "filename": os.path.join(LOG_DIR, "app.log"),
                "maxBytes": 1024 * 1024 * 10,
                "backupCount": 10,
                "formatter": "verbose",
            },
            # Deliberately REDEFINES the base's "django_file" rather than
            # adding a second handler under a new name. Both wrote to
            # LOG_DIR/django.log; two RotatingFileHandlers on one file rotate
            # against each other. Now the base's entry is refined -- bigger
            # files, more backups, verbose format -- and there is still exactly
            # one writer.
            "django_file": {
                "level": "INFO",
                "class": "logging.handlers.RotatingFileHandler",
                "filename": os.path.join(LOG_DIR, "django.log"),
                "maxBytes": 1024 * 1024 * 10,
                "backupCount": 10,
                "formatter": "verbose",
            },
            "file_error": {
                "level": "ERROR",
                "class": "logging.handlers.RotatingFileHandler",
                "filename": os.path.join(LOG_DIR, "error.log"),
                "maxBytes": 1024 * 1024 * 10,
                "backupCount": 10,
                "formatter": "verbose",
            },
            "file_security": {
                "level": "INFO",
                "class": "logging.handlers.RotatingFileHandler",
                "filename": os.path.join(LOG_DIR, "security.log"),
                "maxBytes": 1024 * 1024 * 10,
                "backupCount": 10,
                "formatter": "verbose",
            },
        },
        "loggers": {
            # Loggers redefined for production. Every logger NOT named here --
            # scitex.errors and the four app loggers among them -- keeps the
            # base's handlers, error_store included.
            "django": {
                "handlers": ["django_file", "error_store"],
                "level": "INFO",
                "propagate": False,
            },
            # error_store is re-listed because redefining a logger replaces its
            # handler list. Dropping it here is the exact defect this file had:
            # a 500 reached error.log and nobody else.
            "django.request": {
                "handlers": ["file_error", "error_store"],
                "level": "ERROR",
                "propagate": False,
            },
            "django.security": {
                "handlers": ["file_security", "error_store"],
                "level": "INFO",
                "propagate": False,
            },
            "scitex": {
                "handlers": ["file_app", "file_error", "error_store"],
                "level": "INFO",
                "propagate": False,
            },
        },
        # Root logger catches everything else. On the operator rail since the
        # rail became the grouped error store (2026-12-04): an unbounded message
        # set now costs one counter per group and only NEW groups mail (capped
        # per hour), so the old reason to keep root off it -- a mailbox the
        # operator learns to mute -- no longer applies.
        "root": {
            "handlers": ["file_error", "error_store"],
            "level": "ERROR",
        },
    },
)

# EOF


# ---------------------------------------------------------------------------
# Content-hashed static URLs (opt-in, prod/staging only)
# ---------------------------------------------------------------------------
# Only the environments whose entrypoint runs collectstatic may use the manifest
# backend — it resolves {% static %} through staticfiles.json, which does not
# exist until collectstatic has run. See config/settings/settings_static.py for
# why the hashing is load-bearing (stale CSS + fresh JS rendered the launcher as
# two columns of stacked icons on a real phone).
from .settings_static import hashed_storages  # noqa: E402

STORAGES = hashed_storages(STORAGES)  # noqa: F405

# EOF
