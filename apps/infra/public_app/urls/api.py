#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Public App API URLs

REST API endpoints:
- Server status, health, versions, and metrics

- MCP tools
- Research tools API (image metadata, docx2tex)

Statistics and plotting are served by API contract v1 (/api/v1/stats/,
/api/v1/figrecipe/figures/render) from the leaf packages.
"""

from django.urls import path

from .. import api_views, views
from ..api_github import github_counts

urlpatterns = [
    path("api/landing/github-counts/", github_counts, name="landing-github-counts"),
    # Status API endpoints
    #
    # api/status/ is the JSON twin of the /server-status/ PAGE — same collector,
    # same deadline, same three-valued UNKNOWNs. It exists so status.scitex.ai
    # (a Cloudflare Worker, deliberately not hosted on the NAS it monitors) can
    # show the hub's internals, which no outside-in probe can see.
    path("api/status/", views.status_api, name="status_api"),
    path("api/public-status/", views.public_status_api, name="public-status-api"),
    path("api/server-status/", views.server_status_api, name="server_status_api"),
    path(
        "api/server-health/",
        views.server_health_status_api,
        name="server_health_status_api",
    ),
    path("api/versions/", views.versions_api, name="versions_api"),
    path(
        "api/server-metrics/history/",
        views.server_metrics_history_api,
        name="server_metrics_history",
    ),
    path(
        "api/server-metrics/export/",
        views.server_metrics_export_csv,
        name="server_metrics_export",
    ),
    # Chart data for /server-status/. Replaces the old
    # api/server-metrics/chart/<metric_type>/ PNG route, whose Celery
    # pre-generation wrote into a non-shared container path and therefore
    # answered 503 for its entire life (removed 2026-07-30).
    path(
        "api/server-metrics/series/",
        views.server_metrics_series_api,
        name="server_metrics_series",
    ),
    # MCP tools API
    path(
        "api/mcp/tools/",
        api_views.mcp_tools_api,
        name="api_mcp_tools",
    ),
    # Research tools API
    path(
        "api/read-image-metadata/",
        api_views.read_image_metadata,
        name="api_read_image_metadata",
    ),
    path(
        "api/docx2tex/",
        api_views.docx2tex_convert,
        name="api_docx2tex",
    ),
]

# EOF
