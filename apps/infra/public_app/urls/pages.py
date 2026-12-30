#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Public App Page URLs

Template-serving and page views:
- SEO files (robots.txt)
- Landing and concept pages
- Documentation pages
- Status pages
- API key management
- Release notes
"""

from django.shortcuts import redirect
from django.urls import path
from django.views.generic import RedirectView

from apps.workspace.docs_app import docs_text

from .. import views
from ..views import api_reference, skill_library

urlpatterns = [
    # SEO files
    path("robots.txt", views.robots_txt, name="robots_txt"),
    # Agent discovery (llmstxt.org; MCP server card), generated from the
    # operation catalogue. Files, so no trailing slash.
    path("llms.txt", api_reference.llms_txt, name="llms_txt"),
    path("llms-full.txt", api_reference.llms_full_txt, name="llms_full_txt"),
    path(
        ".well-known/mcp.json",
        api_reference.mcp_server_card,
        name="mcp_server_card",
    ),
    # Landing
    path("", views.index, name="index"),
    path("landing/", views.index, name="landing"),
    path("cloud/", lambda request: redirect("public_app:index"), name="cloud"),
    # Concept and vision pages
    path("about/", views.about, name="about"),
    path("setup/", views.setup_guide, name="setup"),
    path("open-source/", views.open_source, name="open_source"),
    path("demos/", views.demos, name="demos"),
    path("demos/watch/<str:video_id>/", views.video_player, name="video_player"),
    # Development site only (404 elsewhere): views/watch_library.py
    path("demos/library/", views.watch_grid, name="watch_grid"),
    path("demos/library/<str:piece_id>/", views.watch_piece, name="watch_piece"),
    # path("vision/", views.vision, name="vision"),
    path("publications/", views.publications, name="publications"),
    path("contributors/", views.contributors, name="contributors"),
    path("recruit/", views.recruit, name="recruit"),
    path("pricing/", views.pricing, name="pricing"),
    # Services + inquiry (cash-runway entry point; JP-first)
    path("services/", views.services, name="services"),
    # Public security / trust page (implemented protections + live test count)
    path("security/", views.security, name="security"),
    # Reference pages
    path("keyboard-shortcuts/", views.keyboard_shortcuts, name="keyboard_shortcuts"),
    # Legal and contact pages
    path("contact/", views.contact, name="contact"),
    path("donate/", views.donate, name="donate"),
    # Funding and sustainability (operator priority, beta entry surface).
    # The page renders data/funding.json via funding.funding_plan(); the
    # manifest is served verbatim at /.well-known/funding.json.
    path("funding/", views.fundraising, name="funding"),
    path(
        ".well-known/funding.json",
        views.funding_manifest,
        name="funding_manifest",
    ),
    path("privacy/", views.privacy_policy, name="privacy"),
    path("terms/", views.terms_of_use, name="terms"),
    # The rewritten texts, public before they take effect (linked from the
    # change notice mail); they redirect to the pages above once the flag flips.
    path("terms/upcoming/", views.terms_upcoming, name="terms_upcoming"),
    path("privacy/upcoming/", views.privacy_upcoming, name="privacy_upcoming"),
    path("cookies/", views.cookie_policy, name="cookies"),
    # 特定商取引法に基づく表記 (legally required before charging JP customers)
    path("tokushoho/", views.tokushoho, name="tokushoho"),
    # English reference version (supplementary; the JA page stays the
    # legally binding disclosure for Japanese consumers)
    path("tokushoho-en/", views.tokushoho_en, name="tokushoho_en"),
    # Billing (Stripe scaffold; checkout is staff-only while testing,
    # webhook is CSRF-exempt but signature-verified)
    path("billing/checkout/", views.billing_checkout, name="billing_checkout"),
    path("billing/start-setup/", views.start_card_setup, name="billing_start_setup"),
    path("billing/webhook/stripe/", views.stripe_webhook, name="stripe_webhook"),
    path("billing/subscribe/", views.start_subscription, name="billing_subscribe"),
    path(
        "billing/subscribe/checkout/",
        views.start_subscription_checkout,
        name="billing_subscribe_checkout",
    ),
    path("billing/cancel/", views.cancel_subscription, name="billing_cancel"),
    path(
        "billing/academic-review/",
        views.request_academic_review,
        name="billing_academic_review",
    ),
    path("billing/portal/", views.open_billing_portal, name="billing_portal"),
    # Demo page
    path("demo/", views.demo, name="demo"),
    # Web API documentation
    path("docs/web-api/", views.api_docs, name="api_docs"),
    path("docs/web-api/skill/", views.api_docs_skill, name="api_docs_skill"),
    path("docs/web-api/catalog.json", views.api_docs_catalog, name="api_docs_catalog"),
    path(
        "docs/web-api/operations.json",
        api_reference.legacy_operations_json,
        name="api_docs_operations",
    ),
    # API and skills reference: one URL shape for both, keyed by the
    # providing distribution (scitex-sdk api_docs_path / skill_docs_path).
    path("docs/api/", api_reference.api_index, name="api_index"),
    # The page the legacy routes' Deprecation/Link headers name (scitex-sdk
    # api_deprecation.DEFAULT_DOC), at exactly that address; before the
    # <distribution> route, which would read it as a package.
    path(
        "docs/api/deprecations",
        api_reference.api_deprecations,
        name="api_deprecations",
    ),
    path(
        "docs/api/deprecations/",
        RedirectView.as_view(pattern_name="public_app:api_deprecations"),
    ),
    path(
        "docs/api/catalog.json",
        api_reference.api_catalog_json,
        name="api_catalog_json",
    ),
    path(
        "docs/api/<str:distribution>/",
        api_reference.api_section,
        name="api_section",
    ),
    path(
        "docs/api/<str:distribution>/catalog.json",
        api_reference.api_catalog_json,
        name="api_section_json",
    ),
    path(
        "docs/api/<str:distribution>/<str:operation_id>/",
        api_reference.api_operation,
        name="api_operation",
    ),
    # The skills: every text also as plain Markdown, and as files to download.
    path(
        "docs/skills/",
        skill_library.skills_home,
        name="skills_home",
    ),
    path(
        "docs/skills/index.md",
        skill_library.skills_home_text,
        name="skills_home_text",
    ),
    path(
        "docs/skills/all.zip",
        skill_library.all_skills_archive,
        name="all_skills_archive",
    ),
    path(
        "docs/skills/<str:distribution>/",
        skill_library.skills_index,
        name="skills_index",
    ),
    path(
        "docs/skills/<str:distribution>/index.md",
        skill_library.skills_index_text,
        name="skills_index_text",
    ),
    path(
        "docs/skills/<str:distribution>/<str:namespace>.md",
        skill_library.skill_text,
        name="skill_text",
    ),
    path(
        "docs/skills/<str:distribution>/<str:namespace>.zip",
        skill_library.skill_archive,
        name="skill_archive",
    ),
    path(
        "docs/skills/<str:distribution>/<str:namespace>/",
        skill_library.skill_root,
        name="skill_root",
    ),
    path(
        "docs/skills/<str:distribution>/<str:namespace>/<path:name>.md",
        skill_library.skill_page_text,
        name="skill_page_text",
    ),
    path(
        "docs/skills/<str:distribution>/<str:namespace>/<path:name>/",
        skill_library.skill_page,
        name="skill_page",
    ),
    # Every page of the documentation as plain Markdown.
    path("docs/index.md", docs_text.docs_index_text, name="docs_index_text"),
    path("docs/<slug:slug>.md", docs_text.docs_text, name="docs_text"),
    path(
        "docs/web-api/<str:section>/",
        views.api_docs_section,
        name="api_docs_section",
    ),
    path(
        "docs/web-api/scitex-hub-api-docs.<str:fmt>",
        views.api_docs_download,
        name="api_docs_download",
    ),
    # Legacy redirects
    path(
        "api-docs/", lambda r: redirect("public_app:api_docs"), name="api_docs_legacy"
    ),
    path(
        "api-docs/<str:section>/",
        lambda r, section: redirect("public_app:api_docs_section", section=section),
        name="api_docs_section_legacy",
    ),
    # Preserve old public bookmarks while enforcing signup-first entry.
    path(
        "enter/",
        RedirectView.as_view(url="/auth/signup/", permanent=True),
        name="signup_entry_legacy",
    ),
    # Status pages
    path("status/", views.public_status_view, name="public-status"),
    path("server-status/", views.server_status, name="server_status"),
    path("healthz/", views.healthz, name="healthz"),
    # Old address of the API keys page in the account settings
    path(
        "api-keys/",
        RedirectView.as_view(pattern_name="accounts_app:api_keys"),
        name="scitex_api_keys",
    ),
    # Release Notes
    path("releases/", views.releases_view, name="releases"),
    # Staff-only internal demo library (card hub-internal-demo-video-library-20260917).
    # Registered here, not in config/urls.py, so it is resolved before the
    # <str:username>/ catch-all below it — /internal/ must not be read as a username.
    path("internal/demos/", views.internal_demos, name="internal_demos"),
    # <path:name> so a render that keeps its own folder can be served from it; the
    # view still resolves every request through demo_library.resolve_media, which
    # allows at most one folder level and refuses anything that escapes.
    path("internal/demos/media/<path:name>", views.internal_demo_media,
         name="internal_demo_media"),
]

# EOF
