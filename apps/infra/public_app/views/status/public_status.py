#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-22 00:00:00 (ywatanabe)"
# File: /home/ywatanabe/proj/scitex-hub/apps/public_app/views/status/public_status.py
# ----------------------------------------
from __future__ import annotations

import os

__FILE__ = "./apps/public_app/views/status/public_status.py"
__DIR__ = os.path.dirname(__FILE__)
# ----------------------------------------

"""
Public Status Page

A clean, minimal status page inspired by status.claude.ai.
No authentication required. Shows service health at a glance.
"""

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from django.http import JsonResponse
from django.shortcuts import render

from config.django_db_threads import close_database_connections_after

from .health_checks import (
    check_api_services,
    check_database,
    check_redis,
    check_ssh_services,
)

logger = logging.getLogger("scitex")


@close_database_connections_after
def _run_check_safe(fn, status_data):
    """Run a health check, catching exceptions to prevent page failure."""
    try:
        fn(status_data)
    except Exception as e:
        logger.warning("Public status check %s failed: %s", fn.__name__, e)


def _collect_services(status_data):
    """Flatten status_data into a list of service entries for public display."""
    services = []

    # Web Application (if we got here, Django is running)
    services.append(
        {
            "name": "Web Application",
            "status": "operational",
        }
    )

    # Database
    db = status_data.get("database", {})
    if db.get("is_running"):
        services.append({"name": "Database", "status": "operational"})
    else:
        services.append(
            {
                "name": "Database",
                "status": "down",
                "detail": db.get("error", ""),
            }
        )

    # Redis
    redis_info = status_data.get("redis", {})
    if redis_info.get("is_running"):
        services.append({"name": "Redis", "status": "operational"})
    else:
        services.append(
            {
                "name": "Redis",
                "status": "down",
                "detail": redis_info.get("error", ""),
            }
        )

    # SSH Services
    for svc in status_data.get("ssh_services", []):
        if svc.get("is_running"):
            status = "operational"
        else:
            status = "down"
        services.append(
            {
                "name": svc["name"],
                "status": status,
                "detail": svc.get("error", ""),
            }
        )

    # API Services
    for svc in status_data.get("api_services", []):
        health = svc.get("health_class", "")
        if health == "healthy":
            status = "operational"
        elif health == "warning":
            status = "degraded"
        else:
            status = "down"
        services.append(
            {
                "name": svc["name"],
                "status": status,
                "detail": svc.get("details", svc.get("error", "")),
            }
        )

    # 90-day uptime bars from RECORDED data only. The Web Application row is
    # what the per-minute site probe measures (SiteHealthProbe, written by
    # check_site_health): its past days are real. No other service keeps a
    # history yet, so its past days are "unknown" and it shows no percentage,
    # instead of the assumed-operational days this page used to invent.
    try:
        site_days, site_pct = site_uptime_history()
    except Exception as e:  # the database may be the thing that is down
        logger.warning("Public status: uptime history unavailable: %s", e)
        site_days, site_pct = ["unknown"] * UPTIME_DAYS, None
    measured = sum(day != "unknown" for day in site_days)
    for svc in services:
        today = svc["status"]
        if svc["name"] == "Web Application":
            days = list(site_days)
            if days[-1] == "unknown":
                days[-1] = today
            svc["uptime_days"] = days
            svc["uptime_pct"] = site_pct
            svc["uptime_measured_days"] = measured
        else:
            svc["uptime_days"] = ["unknown"] * (UPTIME_DAYS - 1) + [today]
            svc["uptime_pct"] = None

    return services


UPTIME_DAYS = 90


def _day_state(healthy: int, total: int) -> str:
    if total == 0:
        return "unknown"
    ratio = healthy / total
    if ratio >= 0.99:
        return "operational"
    if ratio >= 0.95:
        return "degraded"
    return "down"


def site_uptime_history(days: int = UPTIME_DAYS, now=None):
    """``(states, pct)``: one state per UTC day (oldest first) from the site
    probe's per-minute rows, and the healthy share over the recorded probes
    (``None`` when nothing is recorded)."""
    from datetime import timedelta

    from django.db.models import Count, Q
    from django.db.models.functions import TruncDate

    from apps.infra.public_app.models import SiteHealthProbe

    now = now or datetime.now(timezone.utc)
    first = (now - timedelta(days=days - 1)).date()
    rows = (
        SiteHealthProbe.objects.filter(timestamp__date__gte=first)
        .annotate(day=TruncDate("timestamp", tzinfo=timezone.utc))
        .values("day")
        .annotate(total=Count("id"), healthy=Count("id", filter=Q(is_healthy=True)))
    )
    by_day = {row["day"]: (row["healthy"], row["total"]) for row in rows}
    states = [
        _day_state(*by_day.get(first + timedelta(days=i), (0, 0))) for i in range(days)
    ]
    healthy = sum(h for h, _ in by_day.values())
    total = sum(t for _, t in by_day.values())
    pct = f"{healthy / total * 100:.2f}" if total else None
    return states, pct


def _compute_overall(services):
    """Compute overall status from individual services.

    ``degraded`` means nothing is down, only slow or warning; an outage is
    reported only when at least one service is actually down.
    """
    statuses = [s["status"] for s in services]
    if "down" in statuses:
        return "partial_outage" if statuses.count("down") < len(statuses) else "down"
    if "degraded" in statuses:
        return "degraded"
    return "operational"


def with_checked_at_datetime(data):
    """Copy of the status data with ``checked_at_dt`` for template date filters."""
    try:
        checked_at_dt = datetime.fromisoformat(data.get("checked_at") or "")
    except ValueError:
        checked_at_dt = None
    return {**data, "checked_at_dt": checked_at_dt}


PUBLIC_STATUS_CACHE_KEY = "public_status_v1"
PUBLIC_STATUS_CACHE_TTL = 120  # seconds


def _compute_status_data():
    """Run all public health checks and return structured data.

    Pure computation, no caching. Called by ``_get_status_data`` (lazy)
    and by the celery cache warmer (periodic) — see
    apps.infra.public_app.tasks.health.warm_public_status_cache.
    """
    status_data = {
        "services": [],
        "ssh_services": [],
        "api_services": [],
        "database": {},
        "redis": {},
    }

    checks = [
        check_database,
        check_redis,
        check_ssh_services,
        check_api_services,
    ]

    with ThreadPoolExecutor(max_workers=len(checks)) as pool:
        futures = [pool.submit(_run_check_safe, fn, status_data) for fn in checks]
        for fut in as_completed(futures):
            fut.result()

    services = _collect_services(status_data)
    overall = _compute_overall(services)
    checked_at = datetime.now(timezone.utc).isoformat()

    return {
        "overall": overall,
        "services": services,
        "checked_at": checked_at,
    }


def _get_status_data():
    """Cached wrapper around ``_compute_status_data``.

    The user-facing /status page must be fast. The synchronous health
    checks (DB, Redis, SSH, API) take ~15-20s on a cold path, which is
    intolerable for casual visitors. We serve from a 120s cache; a
    separate celery beat task (warm_public_status_cache, every 60s)
    keeps the cache hot so visitors essentially never hit the cold
    path. On the rare cache miss the user pays the cold cost once and
    primes the cache for the next visitor.

    Refs scitex-orochi#82 (TTFB 17s regression).
    """
    from django.core.cache import cache

    cached = cache.get(PUBLIC_STATUS_CACHE_KEY)
    if cached is not None:
        return cached
    data = _compute_status_data()
    try:
        cache.set(PUBLIC_STATUS_CACHE_KEY, data, PUBLIC_STATUS_CACHE_TTL)
    except Exception:
        # Cache backend unavailable — still serve fresh data, just slow.
        pass
    return data


def public_status_view(request):
    """Render the public status page. No authentication required."""
    data = with_checked_at_datetime(_get_status_data())
    return render(request, "public_app/public_status.html", {"status": data})


def public_status_api(request):
    """JSON API for public status. No authentication required."""
    data = _get_status_data()
    return JsonResponse(data)


# EOF
