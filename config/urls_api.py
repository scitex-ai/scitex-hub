# -*- coding: utf-8 -*-
# Timestamp: 2026-03-09
# File: /home/ywatanabe/proj/scitex-hub/config/urls_api.py
"""
Consolidated top-level API routes (/api/...).
Extracted from config/urls.py for clarity.
"""

from __future__ import annotations

from django.urls import include, path
from django.views.decorators.csrf import csrf_exempt
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from apps.infra.accounts_app.api.user_views import api_search_users
from apps.infra.accounts_app.views.me_token_views import (
    api_me_token_list,
    api_me_token_mint,
    api_me_token_revoke,
)
from apps.infra.accounts_app.views.me_whoami_views import api_me
from apps.infra.gitea_app.views.push_check import push_check
from apps.infra.gitea_app.views.webhook_sync import gitea_sync_webhook
from apps.infra.gitea_app.webhook_auth import require_gitea_signature
from apps.infra.integrations_app.views_events import list_events, receive_event
from apps.infra.project_app.views import api_check_name_availability
from apps.infra.project_app.views.projects.api import (
    api_project_create_jwt,
    api_project_list_jwt,
    api_switch_active_project,
)
from apps.infra.project_app.views.projects.scope_api import api_project_scope
from apps.infra.search_app.views import header_search_api
from apps.workspace.apps_app.views import api_registry_webhook, api_submit_jwt

urlpatterns = [
    # JWT Token endpoints (for programmatic API access)
    path(
        "token/",
        csrf_exempt(TokenObtainPairView.as_view()),
        name="token_obtain_pair",
    ),
    path(
        "token/refresh/",
        csrf_exempt(TokenRefreshView.as_view()),
        name="token_refresh",
    ),
    # Who is this credential — API key, JWT or session. Opaque id, plan,
    # key metadata; 401 only for credential facts. See me_whoami_views.
    path("me/", csrf_exempt(api_me), name="api_me"),
    # User-scoped token management — browser-free token issuance for the
    # operator-12909 CLI publish surface. POST mints (unauthenticated;
    # password-gated + throttled), GET lists user's tokens (authenticated),
    # DELETE revokes by id (authenticated, owner-only).
    path(
        "me/token/",
        csrf_exempt(api_me_token_mint),
        name="api_me_token_mint",
    ),
    path(
        "me/tokens/",
        csrf_exempt(api_me_token_list),
        name="api_me_token_list",
    ),
    path(
        "me/token/<int:token_id>/",
        csrf_exempt(api_me_token_revoke),
        name="api_me_token_revoke",
    ),
    # Project management
    path(
        "project/create/",
        csrf_exempt(api_project_create_jwt),
        name="api_project_create_jwt",
    ),
    path(
        "project/list/",
        csrf_exempt(api_project_list_jwt),
        name="api_project_list_jwt",
    ),
    path(
        "project/switch/",
        api_switch_active_project,
        name="api_switch_active_project",
    ),
    path(
        "project/scope/",
        api_project_scope,
        name="api_project_scope",
    ),
    path(
        "project/check-name/",
        api_check_name_availability,
        name="api_check_name",
    ),
    # App submission + Gitea registry webhook
    path(
        "apps/submit/",
        csrf_exempt(api_submit_jwt),
        name="api_apps_submit_jwt",
    ),
    # Gitea webhooks change state (app approval, org membership), so both
    # require a valid X-Gitea-Signature (HMAC-SHA256, fail closed).
    path(
        "apps/webhook/",
        csrf_exempt(require_gitea_signature(api_registry_webhook)),
        name="api_apps_registry_webhook",
    ),
    # Gitea → Django org/member sync webhook
    path(
        "gitea/webhook/sync/",
        require_gitea_signature(gitea_sync_webhook),
        name="api_gitea_sync_webhook",
    ),
    # Asked by the Git server's hook before it accepts a push. Checks the same
    # signature itself: the body is the push, too large for request.body.
    path("gitea/webhook/push-check/", push_check, name="api_gitea_push_check"),
    # Event bus
    path("events/", receive_event, name="event_receive"),
    path("events/list/", list_events, name="event_list"),
    # User search
    path("users/search/", api_search_users, name="api_search_users"),
    path("search/", header_search_api, name="api_header_search"),
    # Shared workspace API
    path("workspace/", include("apps.infra.workspace_api.urls")),
    # Public Scholar API (v1)
    path("v1/scholar/", include("apps.workspace.scholar_app.urls.public_api")),
    # MCP Tools REST API (auto-generated from MCP tool registry)
    path("v1/tools/", include("apps.infra.mcp_api.urls")),
]

# EOF
