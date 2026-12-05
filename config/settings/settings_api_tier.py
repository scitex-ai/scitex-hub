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
2026-12-04); it is not in the public tier. Sponsored usage is recorded
(shadow mode, API-K007) before anything is enforced.
"""

from __future__ import annotations

import os

SCITEX_API_PUBLIC_TIER = {
    # dataset/scholar search and describe (decision 11) join when those leaves
    # declare exposure="public_eligible"; until then the SDK would refuse them
    # here (tests/config/test_api_public_tier.py guards that).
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
#: more needs an account and a key; free credits are per verified account).
#: Deploy configuration, overridable per environment without a code change.
SCITEX_API_RATE_BUCKETS = {
    "public": {
        "per_minute": _env_int("SCITEX_HUB_API_ANON_PER_MINUTE", 30),
        "per_day": _env_int("SCITEX_HUB_API_ANON_PER_DAY", 1_000),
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
}

#: The proxy-aware client IP the Hub's other rate limiters use.
SCITEX_API_CLIENT_IP = "apps.client_ip.get_client_ip"

#: Hosted MCP (/api/v1/mcp) accepts credential-less sessions; they see and call
#: only what SCITEX_API_PUBLIC_TIER opens to anonymous callers (scitex-sdk
#: >= 0.5.0 gates that per operation). Trade-off: a credential-less request is
#: not sent the 401 challenge, so OAuth clients discover auth through the
#: protected-resource metadata / well-known documents instead.
SCITEX_API_MCP_ANONYMOUS = True

#: Where an anonymous caller turned away by the tier creates a key: named in
#: the refusal (scitex-sdk >= 0.5.1) and returned as its `link`.
SCITEX_API_KEYS_URL = "/accounts/settings/api-keys/"

#: Credit gate and promotion-budget degradation before a call runs.
SCITEX_API_ADMISSION = "apps.infra.spend_app.services.api_admission.ApiAdmission"
#: The credit ledger books every call after it ran (payer caller or promotion).
SCITEX_API_METER = "apps.infra.spend_app.credits.meter.ApiUsageMeter"
