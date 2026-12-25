# -*- coding: utf-8 -*-
# File: config/settings/settings_shared.py
"""
Django settings for SciTeX Hub project.
Base settings shared across all environments.
Sub-modules: settings_celery, settings_logging, settings_auth,
settings_integrations, settings_commerce, settings_email, settings_chat
"""

import os
import re
from pathlib import Path

from config import branding
from config._env import (
    getenv_with_legacy_alias as _getenv_alias,
)
from config._env import (
    require_env_with_legacy_alias as _require_env_alias,
)
from config.release_stage import normalize_stage as _normalize_release_stage

from ._keeper_console import keeper_console_apps
from ._optional_apps import (
    _with_host_plugin_apps,
    optional_sdk_ui_template_dirs,
    optional_upstream_apps,
    plugin_store_route_bindings,
)


# ---------------------------------------
# Functions
# ---------------------------------------
def require_env(var_name: str) -> str:
    """Get required environment variable or raise clear error.

    Honors the legacy ``SCITEX_CLOUD_*`` alias of ``SCITEX_HUB_*`` (ADR-0001):
    if the canonical name is unset but the deprecated alias is set, the alias
    value is returned and a ``DeprecationWarning`` is emitted (no silent
    fallback). Strictly one-direction (HUB canonical, CLOUD legacy).
    """
    return _require_env_alias(var_name)


def discover_local_apps():
    """Discover all Django apps in apps/, apps/infra/, and apps/workspace/."""
    apps_path = BASE_DIR / "apps"
    local_apps = []
    if not apps_path.exists():
        return local_apps

    # Scan subdirectory groups first
    for group in ("infra", "workspace"):
        group_path = apps_path / group
        if group_path.exists():
            for item in sorted(group_path.iterdir()):
                if item.is_dir() and not item.name.startswith("_"):
                    if (item / "apps.py").exists():
                        local_apps.append(f"apps.{group}.{item.name}")

    # Scan flat apps/ level (legacy fallback, future additions)
    for item in sorted(apps_path.iterdir()):
        if item.is_dir() and not item.name.startswith("_"):
            if item.name in ("infra", "workspace", "legacy"):
                continue
            if (item / "apps.py").exists():
                local_apps.append(f"apps.{item.name}")

    return local_apps


def _get_version():
    """Read version from pyproject.toml (single source of truth)."""
    try:
        import tomllib
    except ImportError:
        import tomli as tomllib
    pyproject = Path(__file__).resolve().parent.parent.parent / "pyproject.toml"
    if pyproject.exists():
        with open(pyproject, "rb") as f:
            return tomllib.load(f).get("project", {}).get("version", "unknown")
    return "unknown"


# ---------------------------------------
# Environment identity
# ---------------------------------------
# Drives the tab title marker AND the favicon colour, so an operator can tell
# prod / staging / dev apart from the browser tab alone.
#
# Declared here so there is ALWAYS a value; each concrete settings module
# (settings_dev / settings_staging / settings_prod) then OVERRIDES it with its
# literal environment -- that override, not this env-var default, is the
# source of truth. `normalize_env` raises on an unknown value, so a typo fails
# fast at boot instead of silently serving the wrong environment's favicon.
SCITEX_ENV = branding.normalize_env(os.environ.get("SCITEX_HUB_ENV", "development"))

# The hub always renders apps EMBEDDED. A standalone SciTeX app (e.g.
# `scitex-writer gui` on its own port) sets this to branding.MODE_STANDALONE
# so its tab reads "Writer — SciTeX (standalone)" instead of "Writer — SciTeX".
SCITEX_APP_MODE = branding.MODE_HUB

# Host services for plugin leaves (providers, API wiring, store tenancy).
from .settings_host_services import *  # noqa: F401,F403,E402

# ---------------------------------------
# Paths
# ---------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent.parent
ROOT_URLCONF = "config.urls"
# NOTE: LOG_DIR is deliberately NOT computed here. It is owned by
# settings_logging.py (the module that actually builds the
# RotatingFileHandlers) and reaches this module's namespace via
# `from .settings_logging import *` below. A duplicate computation used
# to live here too; it was dead code (silently overwritten by that
# import) that also created an unused GITIGNORED/logs directory on every
# boot. Removed together with the GITIGNORED/logs fallback itself -- see
# incident hub-prod-outage-celery-log-permission (2026-07-09/10).

# Static/media config (incl. the content-hashing storage backend) lives in
# settings_static.py — see the long note there on why the hashing is
# load-bearing, not cosmetic.
from .settings_static import *  # noqa: F401,F403,E402
from .settings_static import configure as _configure_static  # noqa: E402

globals().update(_configure_static(BASE_DIR))

# Vite dev server port for dev app TypeScript (container Vite)
VITE_DEV_APP_PORT = 5174

from .settings_uploads import *  # noqa: F401,F403,E402 (request-body limits)

LOGIN_URL = "/auth/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/"

# ---------------------------------------
# Metadata
# ---------------------------------------
SCITEX_HUB_VERSION = _get_version()
# Release stage shown in the header, landing banner and About page: alpha,
# beta or stable (stable shows no stage notice). ONE setting; every stage label
# reads it through config.release_stage. Unknown values fail at startup.
SCITEX_HUB_RELEASE_STAGE = _normalize_release_stage(
    os.environ.get("SCITEX_HUB_RELEASE_STAGE")
)
UMAMI_WEBSITE_ID = _getenv_alias("SCITEX_HUB_UMAMI_WEBSITE_ID", "")
UMAMI_SCRIPT_URL = _getenv_alias(
    "SCITEX_HUB_UMAMI_SCRIPT_URL", "https://cloud.umami.is/script.js"
)

# ---------------------------------------
# Unix identity the WEB process serves as
# ---------------------------------------
# Declared HERE, once, because this identity is a property of the DEPLOYMENT,
# not of whichever service happens to use it. CI runners may not have the
# production account, so every caller must treat an unresolvable value as an
# explicit deployment error.
#
# Accepted forms: a user NAME (`scitex`), a numeric uid (`1000`), or an explicit
# `<user>:<group>` pair of either (`scitex:scitex`, `1000:1000`). A name is
# resolved through pwd/grp and an unresolvable value fails loudly. There is no
# fallback to "whoever happens to be running" because that may be root.
APP_UNIX_OWNER = _getenv_alias("SCITEX_HUB_APP_UNIX_OWNER", "scitex") or "scitex"

# ---------------------------------------
# Security
# ---------------------------------------
# Honors SCITEX_CLOUD_DJANGO_SECRET_KEY as a deprecated alias (ADR-0001).
SECRET_KEY = _getenv_alias("SCITEX_HUB_DJANGO_SECRET_KEY")
if not SECRET_KEY:
    raise ValueError("SCITEX_HUB_DJANGO_SECRET_KEY must be set in environment")

# ---------------------------------------
# Applications
# ---------------------------------------
DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

THIRD_PARTY_APPS = [
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "channels",
    "django_celery_results",
    "django_celery_beat",
    "django.contrib.sites",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    # TOTP + recovery codes; REQUIRED for staff (config/settings/settings_auth.py
    # MFA_* and apps/infra/auth_app/mfa_policy.py).
    "allauth.mfa",
    "allauth.socialaccount.providers.google",
    "allauth.socialaccount.providers.orcid",
    "oauth2_provider",
]

# Required: scitex_ui (available on PyPI as scitex-ui)
THIRD_PARTY_APPS.append("scitex_ui")

# Optional upstream SciTeX apps (figrecipe / writer / storage / cards).
# Which of them are installed, and which AppConfig path each one needs,
# lives in _optional_apps.py — including the scitex-cards rename-window
# shim and the reason it exists. Extracted 2026-08-16.
THIRD_PARTY_APPS.extend(optional_upstream_apps())
# scitex-security's keeper console (/security/keeper/; _keeper_console.py).
THIRD_PARTY_APPS.extend(keeper_console_apps())
# Request-scoped plugin credentials never replace the ambient host store.
PLUGIN_STORE_ROUTE_SECRET_BINDINGS = plugin_store_route_bindings()
# Existing host apps keep their labels and ordering when plugins are discovered.
LOCAL_APPS = discover_local_apps()
THIRD_PARTY_APPS = _with_host_plugin_apps(THIRD_PARTY_APPS, DJANGO_APPS + LOCAL_APPS)

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

# Mirrors config.context_processors.scitex_env's alias normalization.
# Duplicated (not imported) because that module is only safe to import
# once Django app-loading has finished; settings modules must not
# depend on it. scitex-ui>=0.6.1 is required — 0.6.0 never shipped
# middleware.py (merged after that release was cut), and anything
# older than 0.6.1 is sync-only and deadlocks daphne under ASGI (see
# scitex-ui PR #59).
_scitex_hub_env = os.environ.get("SCITEX_HUB_ENV", "development").lower()
if _scitex_hub_env in ("dev",):
    _scitex_hub_env = "development"
elif _scitex_hub_env in ("stag",):
    _scitex_hub_env = "staging"
elif _scitex_hub_env in ("prod",):
    _scitex_hub_env = "production"
SCITEX_UI_ELEMENT_INSPECTOR = _scitex_hub_env in ("development", "staging")

# Host service for leaf apps' project pickers (scitex_ui.project_scope).
SCITEX_PROJECT_PROVIDER = (
    "apps.infra.project_app.services.project_scope.AppAwareHubProjectProvider"
)
SCITEX_PROJECT_PROVIDER_URL = "api_project_scope"
from .settings_scope import SCITEX_APP_SCOPE_CAPABILITIES

# ── Internal-app release channel ────────────────────────────────────────
# Whether "internal"-visibility apps (Cards, Storage, todo, …) are released
# to EVERY authenticated user on this deployment — not just staff. Operator
# ruling (card hub-cards-internal-entitlement-20260913, 2026-09-13): internal
# is a release-channel property, not an admin-role property. Accounts allowed
# to log in to a development deployment are the SciTeX team, so the dev
# settings module forces this True; production keeps it False (internal apps
# hidden unless a deployment deliberately releases them). Staff always see
# internal apps regardless (see can_view_internal_app). Env-overridable so a
# specific deployment can opt in without a code change.
SCITEX_HUB_INTERNAL_APPS_RELEASED = (
    _getenv_alias("SCITEX_HUB_INTERNAL_APPS_RELEASED", "false") or "false"
).lower() in ("1", "true", "yes", "on")

# ── Client IP behind the proxy chain ──────────────────────────────────
# apps.client_ip.get_client_ip honours CF-Connecting-IP / X-Real-IP only when
# the direct peer is in one of these networks: the Docker bridges nginx and
# cloudflared connect from. Comma-separated CIDRs; set it to a single
# unroutable entry (e.g. "0.0.0.0/32") to trust no proxy at all.
CLIENT_IP_TRUSTED_PROXIES = tuple(
    cidr.strip()
    for cidr in os.environ.get(
        "SCITEX_HUB_TRUSTED_PROXY_CIDRS",
        "127.0.0.0/8,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fc00::/7",
    ).split(",")
    if cidr.strip()
)

# ── On-site agent auth (HMAC master secret, server-only) ───────────────
# Never handed to agents. Each terminal session receives only a per-user
# key derived from it (scitex_hub._mcp_tools.api.issue_onsite_credentials);
# OnSiteAuthMiddleware re-derives the claimed user's key and verifies the
# request signature and key age against it. Empty => on-site auth is DISABLED
# (fail closed); it is never a "trusted network" fallback, because the
# previous IP-based signal was client-forgeable (X-Forwarded-For).
ONSITE_AUTH_SECRET = os.environ.get("SCITEX_HUB_ONSITE_SECRET", "")

# ── Developer endpoints (/dev/) ────────────────────────────────────────
# The /dev/ toolbox (design-system catalogue, API test runner, browser-console
# log sink, job canceller) is mounted ONLY when this is explicitly enabled.
# Off by default on every deployment, DEBUG included: DEBUG says how errors
# render, not who may use developer tools. Even when on, every /dev/ route is
# restricted to staff (apps.workspace.dev_app.access). settings_prod forces it
# off and refuses to start if the environment asks for it.
DEV_TOOLS_ENABLED = (
    os.environ.get("SCITEX_HUB_DEV_TOOLS_ENABLED", "false") or "false"
).lower() in ("1", "true", "yes", "on")

# ── The first page as one story ───────────────────────────────────────
# landing_story.html in place of the title and the buttons of the landing page.
# "why-first": why numbers need their data, then how Clew works, the real screen,
# the tools and where they run. "labyrinth": opens with the labyrinth. Prices,
# legal texts and the footer do not change. Empty (the default on every
# deployment, until the operator approves it) shows the page as it is.
LANDING_STORY_ORDERS = ("why-first", "labyrinth")
LANDING_STORY = (os.environ.get("SCITEX_HUB_LANDING_STORY", "") or "").strip().lower()
if LANDING_STORY and LANDING_STORY not in LANDING_STORY_ORDERS:
    raise ValueError(
        f"SCITEX_HUB_LANDING_STORY={LANDING_STORY!r}: "
        f"expected one of {', '.join(LANDING_STORY_ORDERS)}, or nothing"
    )
# The film "What is SciTeX?" in the "why-first" story, one for each language: the
# address of its files on this site without their ending. For /media/videos/a.ja
# there must be a.ja.mp4, a.ja.jpg (the poster, 16:9) and a.ja.vtt (the captions).
# /media/videos/ is kept for 7 days by browsers and by the CDN: put a changed film
# into a new folder (/media/videos/landing/20261225/...) and name that here.
# Empty: the page has no place for a film in that language, and is complete.
LANDING_FILMS = {
    language: (
        os.environ.get(f"SCITEX_HUB_LANDING_FILM_{language.upper()}", "") or ""
    ).strip()
    for language in ("ja", "en")
}
# There is a second file with the voice, a.ja.voice.mp4: the button beside the film
# plays it. The film that starts by itself stays silent in any case.
LANDING_FILM_VOICE = (
    os.environ.get("SCITEX_HUB_LANDING_FILM_VOICE", "") or ""
).strip().lower() in ("1", "true", "yes", "on")
for _film in filter(None, LANDING_FILMS.values()):
    if not _film.startswith("/") or _film.startswith("//"):
        raise ValueError(f"SCITEX_HUB_LANDING_FILM: {_film!r} is not on this site")

# The MIDDLEWARE stack (order-sensitive, commented per entry) lives in its own
# module; imported under the same name so env modules can extend it.
from .settings_middleware import MIDDLEWARE  # noqa: E402, F401

# HTTPS redirect, CSP, Permissions-Policy, admin access, security.txt.
from .settings_security_headers import *  # noqa: E402, F401, F403

# The packages whose skills and pages anybody may read (/docs/skills/, /docs/*.md,
# /ai-setup/). This list alone decides: a package that is not named here stays
# unseen, also when it is installed or a registry names it. All are on PyPI. An
# app made for one customer never belongs here.
PUBLIC_SKILL_PACKAGES = (
    "crossref-local",
    "figrecipe",
    "newb",
    "openalex-local",
    "scitex",
    "scitex-agent-container",
    "scitex-agentic-journal",
    "scitex-app",
    "scitex-audio",
    "scitex-audit",
    "scitex-benchmark",
    "scitex-bridge",
    "scitex-browser",
    "scitex-capture",
    "scitex-cards",
    "scitex-clew",
    "scitex-compat",
    "scitex-config",
    "scitex-container",
    "scitex-context",
    "scitex-core",
    "scitex-cv",
    "scitex-dataset",
    "scitex-datetime",
    "scitex-db",
    "scitex-decorators",
    "scitex-dev",
    "scitex-dict",
    "scitex-dsp",
    "scitex-etc",
    "scitex-events",
    "scitex-genai",
    "scitex-gists",
    "scitex-git",
    "scitex-hpc",
    "scitex-hub",
    "scitex-introspect",
    "scitex-io",
    "scitex-linalg",
    "scitex-live-paper",
    "scitex-logging",
    "scitex-math",
    "scitex-ml",
    "scitex-msword",
    "scitex-nn",
    "scitex-notebook",
    "scitex-notification",
    "scitex-orochi",
    "scitex-os",
    "scitex-parallel",
    "scitex-path",
    "scitex-pd",
    "scitex-plt",
    "scitex-repl",
    "scitex-repro",
    "scitex-resource",
    "scitex-rich-pdf",
    "scitex-scholar",
    "scitex-sdk",
    "scitex-security",
    "scitex-seizure-metrics",
    "scitex-session",
    "scitex-sh",
    "scitex-ssh",
    "scitex-stats",
    "scitex-storage",
    "scitex-str",
    "scitex-template",
    "scitex-tex",
    "scitex-types",
    "scitex-ui",
    "scitex-vpn",
    "scitex-web",
    "scitex-writer",
    "socialia",
)
# Texts of those packages that are not shown, linked or downloaded: they describe
# the inside of one company's work. Remove a line when the package's text is cleaned.
HIDDEN_SKILL_PAGES = (
    "general/01_ecosystem/14_credential-rotation-two-tier",
    "general/01_ecosystem/15_credential-rotation-spartan-pull",
    "general/01_ecosystem/25_dot-scitex-cross-package-soc",
    "general/03_interface/04_skills/06_public-vs-private",
    "general/05_development/13_version-drift-management",
    "scitex-agent-container/02_quick-start",
    "scitex-agent-container/03_python-api",
    "scitex-agent-container/06_http-api",
    "scitex-agent-container/07_a2a-protocol-extension-fields",
    "scitex-agent-container/11_remote-deploy",
    "scitex-agent-container/17_inbound-turn-endpoint",
    "scitex-agent-container/26_credentials-rotation",
    "scitex-agent-container/27_credentials-relogin",
    "scitex-agent-container/40_troubleshooting",
    "scitex-agent-container/42_tui-auth-watchdog",
    "scitex-agent-container/66_a2a-protocol-extension-fields",
    "scitex-agent-container/scitex_smoke_test.py",
    "scitex-audio/06_http-api",
    "scitex-cards/43_consuming-agent-schema-and-crud",
    "scitex-dev/24_host-registry",
    "scitex-genai/12_endpoints",
    "scitex-hpc/04_cli-reference",
    "scitex-hpc/11_reservations-api",
    "scitex-hpc/12_reservation-features",
    "scitex-hpc/13_compatibility-policies",
    "scitex-hpc/14_permanent-allocation-doctrine",
    "scitex-hpc/15_spartan-identity-access-traps",
    "scitex-hpc/20_env-vars",
    "scitex-live-paper/02_quick-start",
    "scitex-notification/11_agent-update-sender",
    "scitex-notification/17_email-drafts",
    "scitex-notification/21_notice-filing",
    "scitex-notification/22_inbox-routing",
)
# The same for any text, in any version, that shows a machine or a home folder of
# ours, or a word of SCITEX_HUB_HIDDEN_SKILL_WORDS (comma-separated).
HIDDEN_SKILL_MARKS = (
    r"/home/ywatanabe\b",
    r"\bscitex-(?:compute|laptop|nas)-\d+",
    *(
        rf"(?i)\b{re.escape(word.strip())}\b"
        for word in os.environ.get("SCITEX_HUB_HIDDEN_SKILL_WORDS", "").split(",")
        if word.strip()
    ),
)

# AUTHENTICATION_BACKENDS lives in settings_auth (imported below).

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ---------------------------------------
# Templates
# ---------------------------------------
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        # SDK UI shell templates (card hub-sdk-ui-shell-bridge-20261007):
        # scitex_sdk.ui registers in INSTALLED_APPS only when its config
        # label is the namespaced scitex_sdk_ui (pre-relabel SDKs claiming
        # scitex_ui stay out: duplicate label). The filesystem loader entry
        # below covers the unregistered case. [] when not installed.
        "DIRS": [BASE_DIR / "templates", *optional_sdk_ui_template_dirs()],
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.infra.project_app.context_processors.version_context",
                "apps.infra.project_app.context_processors.project_context",
                "config.context_processors.cache_buster",
                "apps.infra.spend_app.context_processors.spend_banner",
                "config.context_processors.debug_mode",
                "config.context_processors.scitex_version",
                "config.context_processors.umami_analytics",
                "config.context_processors.site_branding",
                "config.context_processors.scitex_env",
                "config.context_processors.writer_api_base",
                "config.context_processors.mounted_app_launcher",
                "config.context_processors.header_logo",
                "apps.infra.workspace_app.context_processors.workspace_context",
            ],
            "loaders": [
                "django.template.loaders.filesystem.Loader",
                "django.template.loaders.app_directories.Loader",
            ],
            # SDK UI shell tag library (card hub-sdk-ui-shell-bridge-20261007):
            # scitex_sdk.ui may or may not be in INSTALLED_APPS (label-gated
            # registration), so tag discovery cannot be relied on — register
            # scitex_i18n (also provides {% scitex_js_catalog %}) by Python
            # path.
            # Lazy: only imported by templates that {% load %} it.
            "libraries": {
                "scitex_i18n": "scitex_sdk.ui.templatetags.scitex_i18n",
            },
        },
    },
]

# ---------------------------------------
# Database (override in environment settings)
# ---------------------------------------
# PostgreSQL is the ONLY supported engine, per the 2026-08-29 fleet ruling
# that removed every embedded file-backed database from the ecosystem. There
# is deliberately no second branch here: an environment that cannot reach
# Postgres must fail loudly at connect time rather than silently degrade onto
# a local file whose contents nobody else can see.
#
# Every environment module (settings_dev / settings_staging / settings_prod)
# reassigns DATABASES, so this block is the base for a direct
# `config.settings.settings_shared` import only.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": _getenv_alias("SCITEX_HUB_DB_NAME", "scitex_hub"),
        "USER": _getenv_alias("SCITEX_HUB_DB_USER", "scitex"),
        "PASSWORD": _getenv_alias("SCITEX_HUB_DB_PASSWORD", ""),
        "HOST": _getenv_alias("SCITEX_HUB_DB_HOST", "localhost"),
        "PORT": _getenv_alias("SCITEX_HUB_DB_PORT", "5432"),
        "ATOMIC_REQUESTS": False,
        "CONN_MAX_AGE": 600,
        "OPTIONS": {
            "connect_timeout": 10,
        },
    }
}

# ---------------------------------------
# Cache + Sessions
# ---------------------------------------
from ._redis_auth import authenticated_redis_url  # noqa: E402

# The URL stays password-free in the env file; SCITEX_HUB_REDIS_PASSWORD is
# added here when the deployment sets one (see _redis_auth).
REDIS_URL = authenticated_redis_url(
    _getenv_alias("SCITEX_HUB_REDIS_URL", "redis://127.0.0.1:6379/1")
)

try:
    import redis as _redis

    # Short, explicit timeouts so an unreachable / unanswered Redis fails
    # fast and we fall back to local cache, instead of blocking settings
    # import (and therefore django.setup()) on a hanging TCP connect — e.g.
    # under WSL2 where a closed port may hang rather than refuse.
    _r = _redis.from_url(REDIS_URL, socket_connect_timeout=0.5, socket_timeout=0.5)
    _r.ping()
    _redis_ok = True
except (ImportError, Exception):
    _redis_ok = False

# Sessions persist in the database (cached_db); the Redis accelerator has its
# own database, so a default-cache clear() signs nobody out (_session_store).
from ._session_store import SESSIONS_CACHE_ALIAS, cache_and_session_settings  # noqa: E402

_sessions_url = _getenv_alias("SCITEX_HUB_REDIS_SESSIONS_URL", "")
CACHES, SESSION_ENGINE = cache_and_session_settings(
    REDIS_URL,
    _redis_ok,
    authenticated_redis_url(_sessions_url) if _sessions_url else "",
)
SESSION_CACHE_ALIAS = SESSIONS_CACHE_ALIAS

SESSION_COOKIE_AGE = 86400
#: A sign-in with "Remember me" ticked lasts this long (14 days), instead of
#: SESSION_COOKIE_AGE: with only one day, a remembered sign-in still asked for
#: the password every day. Unticked, the session ends with the browser.
REMEMBER_ME_SESSION_AGE = 14 * 24 * 60 * 60

# ---------------------------------------
# Channel Layers
# ---------------------------------------
try:
    import redis as _redis2

    _redis_url2 = authenticated_redis_url(
        _getenv_alias("SCITEX_HUB_REDIS_URL", "redis://127.0.0.1:6379/2")
    )
    # Same fast-fail timeouts as the cache probe above — never block
    # settings import on an unreachable Redis.
    _redis2.from_url(_redis_url2, socket_connect_timeout=0.5, socket_timeout=0.5).ping()
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {"hosts": [_redis_url2]},
        },
    }
except (ImportError, Exception):
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

# ---------------------------------------
# Password validation / i18n / misc
# ---------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"
    },
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# i18n rails — English default, Japanese for legal/landing pages
# (特定商取引法に基づく表記 etc.). Message catalogs live in locale/;
# regenerate with:
#   python manage.py makemessages -l ja
#   python manage.py compilemessages
LANGUAGES = [
    ("en", "English"),
    ("ja", "日本語"),
]
# The language a visitor gets until they pick one in the footer (a Japanese
# deployment sets "ja"); the browser's Accept-Language is never used, and an
# explicit choice (the django_language cookie) always wins. A link may carry the
# language (?lang=ja): it holds until the browser is closed.
SCITEX_HUB_DEFAULT_LANGUAGE = (
    _getenv_alias("SCITEX_HUB_DEFAULT_LANGUAGE", "en") or "en"
).split("-")[0]
if SCITEX_HUB_DEFAULT_LANGUAGE not in dict(LANGUAGES):
    SCITEX_HUB_DEFAULT_LANGUAGE = "en"
LOCALE_PATHS = [BASE_DIR / "locale"]

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Outgoing mail (transport, senders, ops-alert recipients).
from .settings_email import *  # noqa: E402, F401, F403

SITE_URL = _getenv_alias("SCITEX_HUB_SITE_URL", "http://127.0.0.1:8000")

# Campaign chat + SciTeX-funded chat.
# ---------------------------------------
# Sub-module imports (celery, logging, auth, integrations)
# ---------------------------------------
from .settings_auth import *  # noqa: E402, F401, F403
from .settings_celery import *  # noqa: E402, F401, F403
from .settings_chat import *  # noqa: E402, F401, F403
from .settings_commerce import *  # noqa: E402, F401, F403
from .settings_errors import *  # noqa: E402, F401, F403
from .settings_integrations import *  # noqa: E402, F401, F403
from .settings_logging import *  # noqa: E402, F401, F403
from .settings_projects import *  # noqa: E402, F401, F403
from .settings_push import *  # noqa: E402, F401, F403

# SIMPLE_JWT requires SECRET_KEY defined above
SIMPLE_JWT = get_simple_jwt_settings(SECRET_KEY)  # noqa: F405

# EOF
