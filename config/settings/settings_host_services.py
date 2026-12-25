# -*- coding: utf-8 -*-
# File: config/settings/settings_host_services.py
"""Host services the hub offers its plugin leaves (star-imported by settings_shared).

Which callables answer a leaf's questions -- the requester's volumes and home,
an authorized project's storage and store, the light-job runner, the API
caller and idempotency store -- plus the API tier, the legacy-API deprecation
table and the store-tenancy credentials. Extracted from settings_shared.py
(2026-12-16) so that module stays under the file-size limit.
"""

import os

# A plugin leaf asks the hub which directories belong to the requester.
SCITEX_STORAGE_VOLUMES_PROVIDER = (
    "apps.workspace.apps_app.services.plugin_volumes.user_volumes"
)
SCITEX_USER_HOME_PROVIDER = "apps.workspace.apps_app.services.plugin_volumes.user_home"

# Usernames admitted to restricted-audience plugin mounts (staff and
# superusers always pass). Deployment DATA, not app logic. Defaults to the
# fleet-operator allowlist the Agents mount historically admitted, so the
# operator's account keeps working without Django staff; set
# SCITEX_HUB_PLUGIN_OPERATORS explicitly to take over.
SCITEX_HUB_PLUGIN_OPERATORS = [
    value.strip()
    for value in os.environ.get(
        "SCITEX_HUB_PLUGIN_OPERATORS",
        os.environ.get("SCITEX_AGENT_CONTAINER_LIFECYCLE_OPERATORS", ""),
    ).split(",")
    if value.strip()
]

# Project-scope apps (scitex-stats project-default mode, scitex-ui picker) ask the
# hub where an AUTHORIZED project's files live and whether this request may write.
# Request-aware: the class resolves the project through the same access-scoped lookup
# the picker lists from, and answers per request, not per process. It is NOT the
# picker itself — a provider entry carries display metadata, never a path.
SCITEX_PROJECT_STORAGE = (
    "apps.infra.project_app.services.project_scope.HubProjectStorage"
)
SCITEX_PROJECT_STORE = "apps.infra.project_app.services.project_store.HubProjectStore"
# Light compute jobs (scitex-hpc's compute.jobs.* operations) run through the
# isolated platform's helper only; the runner refuses (503) unless
# SCITEX_HUB_LIGHT_JOBS_ENABLED and the helper are configured (.env.example).
SCITEX_COMPUTE_RUNNER = (
    "apps.workspace.console_app.services.light_jobs.HubLightJobRunner"
)
SCITEX_API_AUTHENTICATOR = "apps.infra.project_app.services.project_store.api_key_user"
# Leaf REST APIs at /api/v1/<package>/ (scitex_sdk.app.api_serve). The hub
# mounts every scitex.apis plugin from a SciTeX distribution GENERICALLY — no
# leaf-specific code here — and answers the SDK's host hooks: who is calling
# (API key scopes or the session), and where idempotency keys live. The public
# light compute tier, rate limits, admission (credit gate) and metering (the
# credit ledger) are in settings_api_tier.
SCITEX_API_CALLER = "apps.infra.accounts_app.services.api_caller.api_caller"
def _csv_setting(variable: str) -> tuple[str, ...]:
    return tuple(name.strip() for name in os.getenv(variable, "").split(",") if name.strip())


#: Packages this deployment trusts besides our own. One named here without a
#: wildcard has to be installed: without it nobody knows which materials it
#: keeps confidential (project_app.services.app_registrations).
SCITEX_HUB_API_NAMED_DISTRIBUTIONS = _csv_setting("SCITEX_HUB_API_TRUSTED_DISTRIBUTIONS")
SCITEX_API_TRUSTED_DISTRIBUTIONS = (
    "scitex-*",
    "figrecipe",
    *SCITEX_HUB_API_NAMED_DISTRIBUTIONS,
)
SCITEX_HUB_CHAT_PROJECT_API_PACKAGES = _csv_setting(
    "SCITEX_HUB_CHAT_PROJECT_API_PACKAGES"
)
SCITEX_HUB_LAUNCHER_CUSTOM_APPS = tuple(
    dict.fromkeys(_csv_setting("SCITEX_HUB_LAUNCHER_CUSTOM_APPS"))
)
SCITEX_HUB_LAUNCHER_CUSTOM_LABEL = (
    os.getenv("SCITEX_HUB_LAUNCHER_CUSTOM_LABEL", "").strip() or "Custom"
)
SCITEX_API_IDEMPOTENCY_STORE = "scitex_sdk.app.api_serve.CacheIdempotencyStore"
from .settings_api_tier import *  # noqa: F401,F403,E402 (public tier, §12)
# Legacy public API families and their v1 successors (API-H003). Sunset is the
# beta launch date + 6 months (scholar search: 12), operator decision 3. The
# beta launch date is NOT decided yet: while it is unset no Sunset header is
# sent (a guessed removal date would be a promise nobody made).
from config.api_surface import LEGACY_DEPRECATIONS as SCITEX_API_DEPRECATIONS  # noqa: E402

SCITEX_API_BETA_LAUNCH_DATE = os.environ.get("SCITEX_API_BETA_LAUNCH_DATE") or None
# Operator-only credentials. An absent mapping leaves private stores unavailable;
# no managed-store fallback or schema/data migration is performed here.
SCITEX_STORE_TENANT_SECRETS = os.environ.get("SCITEX_HUB_STORE_TENANT_SECRETS", "")
SCITEX_STORE_OWNER = os.environ.get("SCITEX_HUB_STORE_OWNER_ROLE", "scitex_cloud_owner")
# Administration connection that provisions each project owner's tenant and
# each project's Clew scope on first use (scitex-hub#1231). Needs CREATEROLE
# and CREATE on the store database plus membership in the owner role; it is
# used only by services.project_store_provisioning. SECRET in the name makes
# Django's error reporter redact it. Unset: only hand-configured tenants work.
SCITEX_STORE_PROVISIONER_SECRET = os.environ.get("SCITEX_HUB_STORE_PROVISIONER_DSN", "")
