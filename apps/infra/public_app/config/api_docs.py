#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2025-02-05 (ywatanabe)"
# File: /home/ywatanabe/proj/scitex-hub/apps/public_app/config/api_docs.py
# ----------------------------------------
from __future__ import annotations

"""
API Documentation Configuration

Centralized configuration for API documentation sections.
This enables programmatic testing and consistent navigation.
"""

# API Documentation Sections
# Each section has:
#   - emoji: Section emoji (separate for proper rendering)
#   - text: Section title text
#   - title: Full display title (emoji + text)
#   - template: Path to the template partial
#   - subsections: List of subsections with id, title, and emoji
API_DOC_SECTIONS = {
    "interfaces": {
        "emoji": "🧩",
        "text": "Interfaces and providers",
        "title": "Interfaces and providers",
        "template": "public_app/pages/api-docs-partials/interfaces.html",
        "visibility": "public",
        "verified": True,
        "subsections": [
            {
                "id": "interface-architecture",
                "title": "Shared architecture",
                "emoji": "🧩",
            },
            {"id": "interface-discovery", "title": "Discovery", "emoji": "🔎"},
            {
                "id": "installed-providers",
                "title": "Installed providers",
                "emoji": "📦",
            },
        ],
    },
    "getting-started": {
        "emoji": "🚀",
        "text": "Getting Started",
        "title": "🚀 Getting Started",
        "template": "public_app/pages/api-docs-partials/getting-started.html",
        "visibility": "public",
        # Every curl example on this page is executed by
        # tests/apps/public_app/test_web_api_getting_started.py.
        "verified": True,
        "subsections": [
            {"id": "create-key", "title": "1. Create an API key", "emoji": "🔑"},
            {"id": "first-call", "title": "2. Check the key", "emoji": "👤"},
            {"id": "domain-call", "title": "3. Search papers", "emoji": "🔍"},
            {"id": "mcp", "title": "4. Connect over MCP", "emoji": "🤖"},
            {"id": "errors", "title": "Errors", "emoji": "⚠️"},
        ],
    },
    "scholar-api": {
        "emoji": "📚",
        "text": "Scholar API",
        "title": "📚 Scholar API",
        "template": "public_app/pages/api-docs-partials/scholar-api.html",
        "visibility": "public",
        "subsections": [
            {"id": "public-search", "title": "Public Search", "emoji": "🌐"},
            {"id": "public-info", "title": "API Info", "emoji": "ℹ️"},
            {"id": "scholar-search", "title": "Search Papers", "emoji": "🔍"},
            {"id": "scholar-databases", "title": "Database Search", "emoji": "🗄️"},
            {"id": "scholar-bibtex", "title": "BibTeX Enrichment", "emoji": "📝"},
            {"id": "scholar-export", "title": "Export Citations", "emoji": "📤"},
            {"id": "scholar-library", "title": "Library Management", "emoji": "📖"},
        ],
    },
    "plot-api": {
        "emoji": "🎨",
        "text": "Plot API",
        "title": "🎨 Plot API",
        "template": "public_app/pages/api-docs-partials/plot-api.html",
        "visibility": "public",
        "badge": "New",
        "subsections": [
            {"id": "plot-quick", "title": "Quick Plot", "emoji": "🖼️"},
            {"id": "plot-create", "title": "Create Plot", "emoji": "🔧"},
            {"id": "plot-csv", "title": "CSV Upload", "emoji": "📁"},
            {"id": "plot-types", "title": "Plot Types", "emoji": "📊"},
        ],
    },
    "stats-api": {
        "emoji": "📊",
        "text": "Stats API",
        "title": "📊 Stats API",
        "template": "public_app/pages/api-docs-partials/stats-api.html",
        "visibility": "public",
        "badge": "New",
        "subsections": [
            {"id": "stats-plot", "title": "Quick Plot", "emoji": "🖼️"},
            {"id": "stats-calculate", "title": "Run Tests", "emoji": "🧪"},
            {"id": "stats-csv", "title": "CSV Upload", "emoji": "📁"},
            {"id": "stats-describe", "title": "Descriptive", "emoji": "📈"},
            {"id": "stats-recommend", "title": "Recommendations", "emoji": "💡"},
            {"id": "stats-effect-size", "title": "Effect Size", "emoji": "📏"},
            {"id": "stats-posthoc", "title": "Post-hoc", "emoji": "🔗"},
            {"id": "stats-power", "title": "Power Analysis", "emoji": "⚡"},
            {"id": "stats-correct", "title": "Corrections", "emoji": "✅"},
            {"id": "stats-flowchart", "title": "Flowchart", "emoji": "🗺️"},
        ],
    },
    "writer-api": {
        "emoji": "✍️",
        "text": "Writer API",
        "title": "✍️ Writer API",
        "template": "public_app/pages/api-docs-partials/writer-api.html",
        "visibility": "internal",
        "subsections": [
            {"id": "writer-sections", "title": "Sections", "emoji": "📑"},
            {"id": "writer-compile", "title": "Compilation", "emoji": "⚙️"},
            {"id": "writer-git", "title": "Version Control", "emoji": "📌"},
        ],
    },
    "project-api": {
        "emoji": "📁",
        "text": "Project API",
        "title": "📁 Project API",
        "template": "public_app/pages/api-docs-partials/project-api.html",
        "visibility": "internal",
        "subsections": [
            {"id": "project-files", "title": "File Operations", "emoji": "📄"},
            {"id": "project-git", "title": "Git Operations", "emoji": "🔀"},
        ],
    },
    "mcp-api": {
        "emoji": "🤖",
        "text": "MCP Server",
        "title": "🤖 MCP Server",
        "template": "public_app/pages/api-docs-partials/mcp-api.html",
        "visibility": "public",
        "badge": "New",
        "subsections": [
            {"id": "mcp-overview", "title": "Overview", "emoji": "📖"},
            {"id": "mcp-connect", "title": "Connect a Client", "emoji": "🔌"},
            {"id": "mcp-auth", "title": "Authentication", "emoji": "🔐"},
            {"id": "mcp-tools", "title": "Available Tools", "emoji": "🛠️"},
        ],
    },
    "resources": {
        "emoji": "📦",
        "text": "Resources",
        "title": "📦 Resources",
        "template": "public_app/pages/api-docs-partials/resources.html",
        "visibility": "internal",
        "subsections": [
            {"id": "sdks", "title": "SDKs & Libraries", "emoji": "🛠️"},
            {"id": "webhooks", "title": "Webhooks", "emoji": "🔔"},
            {"id": "changelog", "title": "Changelog", "emoji": "📋"},
        ],
    },
}

# Order of sections in navigation
API_DOC_SECTION_ORDER = [
    "getting-started",
    "interfaces",
    "scholar-api",
    "plot-api",
    "stats-api",
    "writer-api",
    "project-api",
    "mcp-api",
    "resources",
]

# Default section (landing page): what an API customer needs first. The
# provider reference (``interfaces``) is rendered below it on the landing.
API_DOC_DEFAULT_SECTION = "getting-started"


def get_section(section_key: str) -> dict | None:
    """Get a section by its key."""
    return API_DOC_SECTIONS.get(section_key)


def get_all_sections() -> list[dict]:
    """Get all sections in order."""
    return [{"key": key, **API_DOC_SECTIONS[key]} for key in API_DOC_SECTION_ORDER]


def get_all_subsection_ids() -> list[str]:
    """Get all subsection IDs for testing anchor links."""
    ids = []
    for section in API_DOC_SECTIONS.values():
        for subsection in section.get("subsections", []):
            ids.append(subsection["id"])
    return ids


# ============================================================
# Campaign Token Utilities
# ============================================================
# Format: scitex-hub-campaign-YYYYMMDD-YYYYMMDD-HASHTAG
# Example: scitex-hub-campaign-20250201-20250228-alpha
import re
from datetime import datetime

CAMPAIGN_TOKEN_PATTERN = re.compile(
    r"^scitex-hub-campaign-(\d{8})-(\d{8})-([a-z0-9_-]+)$"
)

# Legacy alias — tokens issued before the scitex-cloud -> scitex-hub rename
# kept the `scitex-cloud-campaign-` prefix. We continue to recognize them
# so existing campaigns do not break, but we emit an explicit
# DeprecationWarning on use (per CLAUDE.md "no silent fallback"). The
# generator always emits the new prefix; only the parser accepts both.
# See docs/adr/0001-rename-scitex-cloud-to-scitex-hub.md.
LEGACY_CAMPAIGN_TOKEN_PATTERN = re.compile(
    r"^scitex-cloud-campaign-(\d{8})-(\d{8})-([a-z0-9_-]+)$"
)


def generate_campaign_token(
    start_date: datetime,
    end_date: datetime,
    hashtag: str,
) -> str:
    """Generate a standardized campaign token.

    Format: scitex-hub-campaign-YYYYMMDD-YYYYMMDD-hashtag

    Args:
        start_date: Campaign start date
        end_date: Campaign end date
        hashtag: Campaign identifier (lowercase alphanumeric, hyphens, underscores)

    Returns:
        Formatted campaign token string in the current (scitex-hub) prefix.
        Legacy ``scitex-cloud-campaign-*`` tokens are still accepted by
        :func:`parse_campaign_token` / :func:`is_valid_campaign_token` but
        are never produced here.
    """
    hashtag_clean = re.sub(r"[^a-z0-9_-]", "", hashtag.lower())
    return (
        f"scitex-hub-campaign-"
        f"{start_date.strftime('%Y%m%d')}-"
        f"{end_date.strftime('%Y%m%d')}-"
        f"{hashtag_clean}"
    )


def parse_campaign_token(token: str) -> dict | None:
    """Parse a campaign token into its components.

    Accepts the current ``scitex-hub-campaign-*`` format and the legacy
    ``scitex-cloud-campaign-*`` alias kept for backward compatibility
    (ADR-0001). Legacy hits emit a ``DeprecationWarning`` so callers see
    them in logs — no silent fallback.

    Args:
        token: Campaign token string

    Returns:
        Dict with start_date, end_date, hashtag, is_active,
        legacy_format flag, or None if invalid.
    """
    match = CAMPAIGN_TOKEN_PATTERN.match(token)
    legacy_format = False
    if not match:
        match = LEGACY_CAMPAIGN_TOKEN_PATTERN.match(token)
        if not match:
            return None
        legacy_format = True
        import warnings

        warnings.warn(
            "scitex-cloud-campaign-* tokens are accepted as a "
            "backward-compatibility alias and will be removed in a future "
            "major release. Re-issue tokens with the scitex-hub-campaign-* "
            "prefix. See docs/adr/0001-rename-scitex-cloud-to-scitex-hub.md.",
            DeprecationWarning,
            stacklevel=2,
        )

    start_str, end_str, hashtag = match.groups()
    try:
        start_date = datetime.strptime(start_str, "%Y%m%d")
        end_date = datetime.strptime(end_str, "%Y%m%d")
        return {
            "start_date": start_date,
            "end_date": end_date,
            "hashtag": hashtag,
            "is_active": start_date <= datetime.now() <= end_date,
            "legacy_format": legacy_format,
        }
    except ValueError:
        return None


def is_valid_campaign_token(token: str) -> bool:
    """Check if a token matches the campaign token format (current or legacy)."""
    return bool(
        CAMPAIGN_TOKEN_PATTERN.match(token)
        or LEGACY_CAMPAIGN_TOKEN_PATTERN.match(token)
    )


# Active campaign tokens for API docs examples
CAMPAIGN_TOKENS = {
    "alpha": {
        "token": "scitex-hub-campaign-20260101-20261231-alpha",
        "description": "Alpha testing campaign",
        "permissions": ["read", "search"],
    },
}


def get_active_campaign_token() -> str | None:
    """Get the currently active campaign token for API examples."""
    now = datetime.now()
    for info in CAMPAIGN_TOKENS.values():
        parsed = parse_campaign_token(info["token"])
        if parsed and parsed["is_active"]:
            return info["token"]
    return None


# EOF
