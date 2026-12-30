#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The public light compute tier of /api/v1 (API contract v1 §12).

Deploy configuration, not contract (API-K008): which operations anyone may call
for free today, under which limits, and with which priority. An operation can
only be enabled here if its leaf declares ``exposure="public_eligible"``;
scitex-sdk refuses an entry above that ceiling and logs it.

Decisions (operator, 2026-11-28, "all (a)"): the broad first-phase list
(decision 11), the limits profiles (decision 10), USD 40/month promotion budget
(decision 9, read by ``spend_app.credits.promotion``), paid > member > public.
PDF compile is a paid API (0.10 USD of credit per accepted compile, operator
2026-12-04); it is not in the public tier, whatever ``ANON_COMPILE`` says (the
anonymous compile pool's settings below are OFF by default and open nothing on
their own). Sponsored usage is recorded (shadow mode, API-K007) before anything
is enforced.
"""

from __future__ import annotations

import os


def _env_flag(name: str) -> bool:
    """A boolean from the deploy environment: on only for 1/true/yes/on."""
    return (os.environ.get(name, "") or "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


#: The anonymous compile pool (operator 2026-12-04, uids 421-423), read by
#: ``apps.infra.spend_app.services.anon_compile`` (which holds the defaults of
#: the keys not set here). OFF by default; while off, admission refuses every
#: anonymous compile with 401 ``api.key_required``. Turning it on does NOT add a
#: public-tier entry: ``writer.compiles.create`` stays a paid, key-only API
#: (#1405), so the flag alone opens nothing to anonymous callers.
ANON_COMPILE = {
    "enabled": _env_flag("SCITEX_HUB_ANON_COMPILE_ENABLED"),
    # Hard monthly stop of the pool (429 host.trial_pool_exhausted); alerts at
    # 50/80/100 % of it.
    "monthly_ceiling_usd": os.environ.get("SCITEX_HUB_ANON_COMPILE_MONTHLY_USD")
    or "1000",
    # One soft alert a day once the day's pool spend passes this.
    "daily_alert_usd": "50",
    "per_ip_per_day": 3,
    "per_ip_concurrent": 1,
}

#: The leaf API operations this Hub serves (scitex-sdk >= 0.5.24): REST
#: /api/v1/<package>/, hosted MCP tools, the catalogue and llms/OpenAPI views
#: all derive from this list. DEFAULT DENY: a trusted leaf's operation that is
#: not listed here is unreachable (404 problem, no MCP tool, no catalogue
#: entry), so a leaf release that declares a new operation never widens the
#: API by itself. Exact operation ids on purpose (no package wildcards): adding
#: one is a reviewed change here. The Hub's own dock (hub.*) is Hub source,
#: admitted by explicit ref, and not governed by this list. A deployment may
#: add ids (comma-separated) via SCITEX_HUB_API_ENABLED_OPERATIONS.
SCITEX_API_ENABLED_OPERATIONS = (
    # claims of a project: register, read, and validate (Clew's verify) against
    # their sources (scitex-clew >= 0.62.0; the project's private store, one
    # request per process; paths outside the project are refused)
    "clew.claims.list",
    "clew.claims.get",
    "clew.claims.create",
    "clew.claims.validate",
    # short Python jobs on the isolated platform (scitex-hpc; runner:
    # console_app.services.light_jobs), only where the deployment runs them:
    # an operation that can only answer "not enabled" is not offered.
    *(
        (
            "compute.jobs.list",
            "compute.jobs.get",
            "compute.jobs.create",
            "compute.jobs.cancel",
            "compute.jobs.tail",
        )
        if _env_flag("SCITEX_HUB_LIGHT_JOBS_ENABLED")
        else ()
    ),
    # datasets: open public datasets (scitex-dataset)
    "dataset.datasets.list",
    "dataset.datasets.get",
    "dataset.cache-entries.get",
    "dataset.project-datasets.list",
    "dataset.project-datasets.create",
    "dataset.project-datasets.fetch",
    "dataset.curated-datasets.list",
    "dataset.curated-datasets.get",
    "dataset.jobs.get",
    # figures from a declarative spec (figrecipe)
    "figrecipe.figures.render",
    # Live Paper reading and comments (scitex-live-paper)
    "live-paper.papers.list",
    "live-paper.papers.download",
    "live-paper.claims.list",
    "live-paper.claims.get",
    "live-paper.citations.list",
    "live-paper.comments.list",
    "live-paper.comments.get",
    "live-paper.comments.create",
    # literature search and BibTeX enrichment (scitex-scholar)
    "scholar.papers.list",
    "scholar.bibtex-entries.enrich",
    # agent skills index (scitex-sdk)
    "sdk.skills.list",
    # statistics (scitex-stats)
    "stats.tests.list",
    "stats.tests.recommend",
    "stats.tests.get",
    "stats.tests.run",
    "stats.factorial-anovas.run",
    "stats.repeated-measures.run",
    "stats.paired-tables.run",
    "stats.agreements.run",
    "stats.robust-regressions.run",
    "stats.normality-checks.run",
    "stats.descriptives.run",
    "stats.effect-sizes.run",
    "stats.power-analyses.run",
    "stats.corrections.run",
    "stats.bootstrap-cis.run",
    # web pages kept as sources, and web search (scitex-web; a search
    # runs on the user's own key, SCITEX_WEB_SEARCH_KEY_HOOK below)
    "web.searches.create",
    "web.sources.create",
    "web.sources.get",
    # manuscript compile (scitex-writer)
    "writer.compiles.create",
    "writer.compiles.get",
    "writer.jobs.get",
    *(
        name.strip()
        for name in os.environ.get("SCITEX_HUB_API_ENABLED_OPERATIONS", "").split(",")
        if name.strip()
    ),
)

# Whose key pays for a web search: the asking user's own (scitex-web).
SCITEX_WEB_SEARCH_KEY_HOOK = "apps.infra.integrations_app.web_search_key.key_of"

SCITEX_API_PUBLIC_TIER = {
    # dataset search and describe (decision 11) join when that leaf declares
    # exposure="public_eligible"; until then the SDK would refuse them here
    # (tests/config/test_api_public_tier.py guards that).
    # literature search: the successor of the keyless legacy
    # /api/v1/scholar/search/, so anonymous search stays open on v1. It waits
    # on external literature APIs, hence its own wall-time profile.
    "scholar.papers.list": {"public": True, "limits": "scholar-search"},
    # statistics
    "stats.tests.list": {"public": True, "limits": "light"},
    "stats.tests.get": {"public": True, "limits": "light"},
    "stats.tests.recommend": {"public": True, "limits": "light"},
    "stats.tests.run": {"public": True, "limits": "stats-inline"},
    "stats.descriptives.run": {"public": True, "limits": "stats-inline"},
    "stats.effect-sizes.run": {"public": True, "limits": "stats-inline"},
    "stats.power-analyses.run": {"public": True, "limits": "stats-inline"},
    "stats.corrections.run": {"public": True, "limits": "stats-inline"},
    "stats.bootstrap-cis.run": {"public": True, "limits": "stats-bootstrap"},
    # figures from a declarative spec
    "figrecipe.figures.render": {"public": True, "limits": "figure-inline"},
    # PDF compile (writer.compiles.create) is NOT here: it is a paid API, 0.10
    # USD of credit per accepted compile (operator 2026-12-04, uid 415;
    # settings.CREDITS["operation_fees_usd"]). Its result reads stay light.
    # It is not re-added while ANON_COMPILE["enabled"] is on either: opening
    # keyless compiles is a separate operator decision, not a flag side effect.
    "writer.compiles.get": {
        "public": True,
        "limits": "pdf-result",
        "requires": "key",
    },
    "writer.jobs.get": {"public": True, "limits": "light", "requires": "key"},
}

#: Hub-defined profiles over the SDK's decided ones. ``pdf-result`` is a light
#: read whose answer is the compiled PDF inline (base64 of <= 20 MB).
SCITEX_API_LIMITS_PROFILES = {
    # The Hub keeps its 20 MiB request-body ceiling (settings_uploads; pinned by
    # tests/config/test_deployed_settings_are_explicit.py), so a public compile
    # bundle is at most 15 MB of sources: base64 of that plus the envelope fits.
    "pdf-compile-public": {
        "max_request_bytes": 20 * 1024 * 1024,
        "extra": {
            "max_bundle_bytes": 15_000_000,
            "max_files": 200,
            "max_pages": 50,
            "max_pdf_bytes": 20_000_000,
            "cpus": 2,
            "slots": 2,
        },
    },
    # Caps of an anonymous-pool compile (ANON_COMPILE): small papers only.
    # Applies only to a public-tier entry that names it; none does today.
    "pdf-compile-anon": {
        "max_request_bytes": 3 * 1024 * 1024,
        "wall_seconds": 60.0,
        # A compile answers a Job: the request holds no synchronous slot.
        "asynchronous": True,
        "extra": {
            "max_bundle_bytes": 2_000_000,
            "max_files": 20,
            "max_pages": 10,
            "max_pdf_bytes": 5_000_000,
            "cpus": 1,
            # Global: anonymous compiles never take a paying user's slot.
            "slots": 1,
        },
    },
    # A public literature search: little CPU, but it waits on the external
    # databases it queries (measured 1.4-11 s), so the light 5 s wall is too
    # short. The leaf holds the search to wall_seconds.
    "scholar-search": {
        "max_request_bytes": 4096,
        "cpu_seconds": 2.0,
        "wall_seconds": 20.0,
        "max_response_bytes": 1 * 1024 * 1024,
    },
    "pdf-result": {
        "max_request_bytes": 4096,
        "cpu_seconds": 1.0,
        "wall_seconds": 5.0,
        "max_response_bytes": 28 * 1024 * 1024,
    },
}


def _env_int(name: str, default: int | None) -> int | None:
    """An integer from the deploy environment; empty or ``none`` means no cap."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    raw = raw.strip().lower()
    return None if raw in ("", "none") else int(raw)


#: Per-class buckets (§12.3). Anonymous callers (no key) get a small per-IP
#: allowance (operator decision 2026-11-29, option A: light operations only;
#: more needs an account and a key; free credits are per verified account):
#: 60 calls an hour per address (operator decision 2026-12-15). The pricing
#: pages print this setting; it is the only copy of the number.
#: Deploy configuration, overridable per environment without a code change.
SCITEX_API_RATE_BUCKETS = {
    "public": {
        "per_minute": _env_int("SCITEX_HUB_API_ANON_PER_MINUTE", None),
        "per_hour": _env_int("SCITEX_HUB_API_ANON_PER_HOUR", 60),
        "per_day": _env_int("SCITEX_HUB_API_ANON_PER_DAY", None),
    },
    "member": {
        "per_minute": _env_int("SCITEX_HUB_API_MEMBER_PER_MINUTE", 120),
        "per_day": _env_int("SCITEX_HUB_API_MEMBER_PER_DAY", 10_000),
    },
    "paid": {
        "per_minute": _env_int("SCITEX_HUB_API_PAID_PER_MINUTE", 600),
        "per_day": _env_int("SCITEX_HUB_API_PAID_PER_DAY", None),
    },
}
SCITEX_API_RATE_LIMITER = "scitex_sdk.app.api_tier.TierRateLimiter"

#: Concurrency slots of synchronous tiered calls, per profile, across workers
#: (paid may use all; member <= 40 %; public <= 20 %).
SCITEX_API_POOLS = {
    "light": 16,
    "stats-inline": 10,
    "stats-bootstrap": 5,
    "figure-inline": 5,
    "scholar-search": 8,
}

#: The proxy-aware client IP the Hub's other rate limiters use.
SCITEX_API_CLIENT_IP = "apps.client_ip.get_client_ip"

#: Hosted MCP (/api/v1/mcp) accepts credential-less sessions; they see and call
#: only what SCITEX_API_PUBLIC_TIER opens to anonymous callers (scitex-sdk
#: >= 0.5.0 gates that per operation). Trade-off: a credential-less request is
#: not sent the 401 challenge, so OAuth clients discover auth through the
#: protected-resource metadata / well-known documents instead.
SCITEX_API_MCP_ANONYMOUS = True

#: ``Origin`` values hosted MCP accepts besides its own (scitex-sdk refuses
#: any other with 403, the DNS-rebinding defence): the web apps of the known
#: remote connectors. A deployment may add more (comma-separated) via
#: SCITEX_HUB_MCP_ALLOWED_ORIGINS. Never "*".
SCITEX_API_MCP_ALLOWED_ORIGINS = (
    "https://claude.ai",
    "https://chatgpt.com",
    "https://chat.openai.com",
    *(
        origin.strip().rstrip("/")
        for origin in os.environ.get("SCITEX_HUB_MCP_ALLOWED_ORIGINS", "").split(",")
        if origin.strip() and origin.strip() != "*"
    ),
)

#: RFC 9728 documents named in the hosted MCP 401 challenges, served at the
#: root by django-oauth-toolkit (config/urls.py). /api/v1/mcp/auth is the
#: credential-only twin a remote connector (Claude custom connector, ChatGPT
#: app) points at: its first request meets the challenge and starts OAuth
#: sign-in at /oauth/. Absolute, so only when the deployment names its address.
_SITE_URL = (
    (os.environ.get("SCITEX_HUB_SITE_URL", "") or os.environ.get("SITE_URL", ""))
    .strip()
    .rstrip("/")
)
_PRM = "/.well-known/oauth-protected-resource"
SCITEX_API_MCP_RESOURCE_METADATA_URL = (
    f"{_SITE_URL}{_PRM}/api/v1/mcp" if _SITE_URL else None
)
SCITEX_API_MCP_AUTH_RESOURCE_METADATA_URL = (
    f"{_SITE_URL}{_PRM}/api/v1/mcp/auth" if _SITE_URL else None
)
#: The same two for the short list (/api/v1/mcp/few): each address is a
#: resource of its own, and a token is good for the one it was issued for.
SCITEX_API_MCP_FEW_RESOURCE_METADATA_URL = (
    f"{_SITE_URL}{_PRM}/api/v1/mcp/few" if _SITE_URL else None
)
SCITEX_API_MCP_FEW_AUTH_RESOURCE_METADATA_URL = (
    f"{_SITE_URL}{_PRM}/api/v1/mcp/few/auth" if _SITE_URL else None
)

#: Where an anonymous caller turned away by the tier creates a key: named in
#: the refusal (scitex-sdk >= 0.5.1) and returned as its `link`.
SCITEX_API_KEYS_URL = "/accounts/settings/api-keys/"

#: Credit gate and promotion-budget degradation before a call runs.
SCITEX_API_ADMISSION = "apps.infra.spend_app.services.api_admission.ApiAdmission"
#: The credit ledger books every call after it ran (payer caller or promotion).
SCITEX_API_METER = "apps.infra.spend_app.credits.meter.ApiUsageMeter"

#: A leaf operation that hands out file bytes answers a signed download_url
#: (scitex_sdk.host.download_link, scitex-sdk >= 0.5.12); a leaf write asks the
#: upload path's spend and quota check (scitex_sdk.host.require_storage_write).
SCITEX_DOWNLOAD_LINKS = "apps.infra.hub_api._host_providers.DownloadLinks"
SCITEX_STORAGE_GATE = "apps.infra.hub_api._host_providers.StorageGate"
