"""
Project App URL Configuration

Feature-based URL organization following FULLSTACK.md guidelines.

This module assembles URLs from all feature modules:
- repository: File browsing, commits, directory navigation
- pull_requests: PR creation, review, merge
- issues: Issue tracking, labels, milestones
- security: Security alerts, scans, advisories
- workflows: CI/CD workflows (pending implementation)
- projects: Project CRUD and settings
- users: User profiles and maintenance
- actions: Social interactions (watch, star, fork)

URL Structure (GitHub-style):
    /<username>/                           - User profile
    /<username>/<slug>/                    - Repository root
    /<username>/<slug>/pulls/              - Pull requests
    /<username>/<slug>/issues/             - Issues
    /<username>/<slug>/security/           - Security
    /<username>/<slug>/actions/            - Workflows (pending)
    /<username>/<slug>/settings/           - Project settings
    /<username>/<slug>/blob/<path>         - File view
    /<username>/<slug>/commit/<hash>/      - Commit detail

Note: This replaces the old user_urls.py and urls.py files.
The main config/urls.py includes this at: path('<str:username>/', include('apps.infra.project_app.urls'))
"""

from django.urls import include, path

from apps.infra.organizations_app import billing as org_billing
from apps.infra.organizations_app import views as org_views

from .. import views
from ..api_views_module import api_views
from ..views import pr as pr_views
from ..views import reviews as review_views
from ..views import security as security_views

app_name = "project_app"


# Wrapper view to pass username from URL kwargs to the view
def user_profile_wrapper(request, username):
    return views.user_profile(request, username)


def repository_maintenance_wrapper(request, username):
    return views.repository_maintenance(request, username)


# Project-level wrapper to include slug
def _public_live_paper_patterns():
    """``<slug>/live/`` read-only Live Paper; [] when the leaf is not installed."""
    try:
        from apps.workspace.live_paper_app import public as public_live_paper
    except ImportError:
        return []
    return [
        path(
            "<slug:slug>/live/",
            include(
                (public_live_paper.urlpatterns, public_live_paper.app_namespace),
                namespace=public_live_paper.NAMESPACE,
            ),
        )
    ]


def _project_jupyter_patterns():
    """``<slug>/jupyter/`` proxy to the project's JupyterLab (SLURM job).

    Owner/member only; see apps/workspace/console_app/services/jupyter_lab.
    [] when the console app is not installed.
    """
    try:
        from apps.workspace.console_app.services.jupyter_lab._proxy_http import (
            jupyter_proxy,
        )
    except ImportError:
        return []
    return [
        path("<slug:slug>/jupyter/", jupyter_proxy, name="project_jupyter"),
        path(
            "<slug:slug>/jupyter/<path:rest>",
            jupyter_proxy,
            name="project_jupyter_path",
        ),
    ]


def project_wrapper_with_feature(feature_urls):
    """
    Helper to create URL patterns that include slug parameter
    before routing to feature modules.
    """
    return feature_urls


urlpatterns = [
    # User-level URLs (no slug required)
    # /<username>/ - Profile/Overview (with ?tab= query params)
    path("", user_profile_wrapper, name="user_profile"),
    # Repository maintenance dashboard
    path(
        "settings/repositories/",
        repository_maintenance_wrapper,
        name="repository_maintenance",
    ),
    # Repository maintenance and health check APIs
    path(
        "api/repository-health/",
        views.api_repository_health,
        name="api_repository_health",
    ),
    path(
        "api/repository-cleanup/",
        views.api_repository_cleanup,
        name="api_repository_cleanup",
    ),
    path("api/repository-sync/", views.api_repository_sync, name="api_repository_sync"),
    path(
        "api/repository-restore/",
        views.api_repository_restore,
        name="api_repository_restore",
    ),
    # Organization settings (must be before <slug:slug>/ catch-all)
    # /<org-slug>/settings/ — org settings page
    path("settings/api/general/", org_views.api_update_general, name="org_api_general"),
    path(
        "settings/api/members/add/",
        org_views.api_add_member,
        name="org_api_add_member",
    ),
    path(
        "settings/api/members/role/",
        org_views.api_update_member_role,
        name="org_api_update_member_role",
    ),
    path(
        "settings/api/members/remove/",
        org_views.api_remove_member,
        name="org_api_remove_member",
    ),
    path("settings/api/delete/", org_views.api_delete_org, name="org_api_delete"),
    path("settings/", org_views.org_settings, name="org_settings"),
    # Before "settings/<section>/": the organisation's Billing page.
    path("settings/billing/", org_billing.org_billing, name="org_billing"),
    path(
        "settings/billing/buy/",
        org_billing.org_buy_credits,
        name="org_buy_credits",
    ),
    path(
        "settings/<str:section>/",
        org_views.org_settings_section,
        name="org_settings_section",
    ),
    # Project-level URLs (require slug parameter)
    # /<username>/<slug>/...
    # Read-only Live Paper, open to anyone for a public project (404 for a
    # private one unless the caller is a member). Before the "<slug>/"
    # includes: their directory catch-all would read "live/" as a folder.
    *_public_live_paper_patterns(),
    # Before the "<slug>/" includes for the same reason (directory catch-all).
    *_project_jupyter_patterns(),
    # Pull Requests feature - /pulls/ prefix
    path("<slug:slug>/pulls/", include("apps.infra.project_app.urls.pull_requests")),
    # Pull Request compare (separate from /pulls/ - GitHub pattern)
    path("<slug:slug>/pull/new/", pr_views.pr_create, name="pr_create"),
    path("<slug:slug>/pull/<int:pr_number>/", pr_views.pr_detail, name="pr_detail"),
    path("<slug:slug>/compare/<str:compare>/", pr_views.pr_compare, name="pr_compare"),
    # Pull Request API endpoints
    path("<slug:slug>/pull/<int:pr_number>/merge/", pr_views.pr_merge, name="pr_merge"),
    path("<slug:slug>/pull/<int:pr_number>/close/", pr_views.pr_close, name="pr_close"),
    path(
        "<slug:slug>/pull/<int:pr_number>/reopen/", pr_views.pr_reopen, name="pr_reopen"
    ),
    path(
        "<slug:slug>/pull/<int:pr_number>/review/",
        pr_views.pr_review_submit,
        name="pr_review_submit",
    ),
    path(
        "<slug:slug>/pull/<int:pr_number>/comment/",
        pr_views.pr_comment_create,
        name="pr_comment_create",
    ),
    # Issues feature
    path("<slug:slug>/issues/", include("apps.infra.project_app.urls.issues")),
    # Review tickets on the Live Paper (Agentic Journal)
    path("<slug:slug>/review/", review_views.review_list, name="review_list"),
    path(
        "<slug:slug>/review/<int:number>/",
        review_views.review_detail,
        name="review_detail",
    ),
    # Security feature
    path("<slug:slug>/security/", include("apps.infra.project_app.urls.security")),
    # Workflows feature (placeholder for now)
    # path('<slug:slug>/actions/', include('apps.infra.project_app.urls.workflows')),
    # Project management (settings, edit, delete)
    path("<slug:slug>/", include("apps.infra.project_app.urls.projects")),
    # Social actions (watch, star, fork)
    path("<slug:slug>/api/", include("apps.infra.project_app.urls.actions")),
    # Repository browsing (must be last as it has catch-all patterns)
    path("<slug:slug>/", include("apps.infra.project_app.urls.repository")),
]
