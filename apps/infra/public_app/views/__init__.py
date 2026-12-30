#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2025-11-28 21:31:00 (ywatanabe)"
# File: /home/ywatanabe/proj/scitex-hub/apps/public_app/views/__init__.py
# ----------------------------------------
from __future__ import annotations

__FILE__ = "./apps/public_app/views/__init__.py"
# ----------------------------------------

"""
Public App Views Package

Exports all view functions for URL routing.
"""

# Landing and marketing pages
# API and developer pages
from .api import (
    api_docs,
    api_docs_catalog,
    api_docs_download,
    api_docs_section,
    api_docs_skill,
    releases_view,
)

# Billing (Stripe scaffold)
from .billing import (
    billing_checkout,
    cancel_subscription,
    open_billing_portal,
    request_academic_review,
    start_card_setup,
    start_subscription,
    start_subscription_checkout,
    stripe_webhook,
)

# Staff-only internal demo library (card hub-internal-demo-video-library-20260917):
# the index is staff-gated inside the view, and the media route serves the same
# directory so internal recordings never need a public static URL.
from .internal_demos import internal_demo_media, internal_demos

# Watch page, development site only
from .watch_library import watch_grid, watch_piece
from .landing import index, premium_subscription

# Legal pages
from .legal import (
    contact,
    cookie_policy,
    donate,
    privacy_policy,
    privacy_upcoming,
    terms_of_use,
    terms_upcoming,
    tokushoho,
    tokushoho_en,
)

# Information pages
from .pages import (
    about,
    contributors,
    demos,
    funding_manifest,
    fundraising,
    keyboard_shortcuts,
    open_source,
    pricing,
    publications,
    recruit,
    security,
    services,
    setup_guide,
    video_player,
)

# SEO views
from .seo import robots_txt

# Status pages
from .status import (
    healthz,
    public_status_api,
    public_status_view,
    server_health_status_api,
    server_metrics_export_csv,
    server_metrics_history_api,
    server_metrics_series_api,
    server_status,
    server_status_api,
    status_api,
    versions_api,
)
from .utils import demo

__all__ = [
    # Landing
    "index",
    "premium_subscription",
    # Pages
    "about",
    "setup_guide",
    "demos",
    "open_source",
    "video_player",
    "internal_demos",
    "internal_demo_media",
    "watch_grid",
    "watch_piece",
    "publications",
    "fundraising",
    "funding_manifest",
    "pricing",
    "services",
    "security",
    "contributors",
    "keyboard_shortcuts",
    "recruit",
    # Legal
    "contact",
    "donate",
    "privacy_policy",
    "privacy_upcoming",
    "terms_of_use",
    "terms_upcoming",
    "cookie_policy",
    "tokushoho",
    "tokushoho_en",
    # Billing
    "billing_checkout",
    "start_card_setup",
    "stripe_webhook",
    "start_subscription",
    "start_subscription_checkout",
    "cancel_subscription",
    "open_billing_portal",
    "request_academic_review",
    # Status
    "public_status_view",
    "public_status_api",
    "server_status",
    "server_status_api",
    "status_api",
    "healthz",
    "server_health_status_api",
    "server_metrics_history_api",
    "server_metrics_export_csv",
    "server_metrics_series_api",
    "versions_api",
    # API
    "api_docs",
    "api_docs_catalog",
    "api_docs_section",
    "api_docs_download",
    "releases_view",
    # SEO
    "robots_txt",
    # Utils
    "demo",
]

# EOF
