#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Hub API Views

Thin wrapper around project_app models and services.
Browse/file endpoints are in api_browse.py.
"""

import json
import logging

from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db.models import Count
from django.http import JsonResponse
from django.template.loader import render_to_string
from django.views.decorators.http import require_http_methods

from apps.infra.project_app.models import Project
from apps.infra.project_app.models.repository.project_managers import (
    public_project_count,
)
from apps.infra.project_app.services.failed_answer import (
    INCOMPLETE_REQUEST,
    NO_PERMISSION,
    NO_PROJECT_SELECTED,
    PROJECT_NOT_FOUND,
    UNREADABLE_REQUEST,
)
from apps.infra.social_app.models import Activity

logger = logging.getLogger(__name__)


@login_required
@require_http_methods(["GET"])
def api_projects_list(request):
    """GET /hub/api/projects/ — List user's projects with metadata."""
    user = request.user
    projects = Project.objects.filter(owner=user).order_by("-updated_at")

    projects_data = [
        {
            "id": project.id,
            "name": project.name,
            "slug": project.slug,
            "description": project.description,
            "visibility": project.visibility,
            "project_type": project.project_type,
            "topics": project.topics,
            "language": project.primary_language or "Unknown",
            "updated_at": (
                project.updated_at.isoformat() if project.updated_at else None
            ),
            "created_at": (
                project.created_at.isoformat() if project.created_at else None
            ),
            "url": f"/{user.username}/{project.slug}/",
            "stars_count": project.projectstar_set.count(),
            "watchers_count": project.projectwatch_set.count(),
            "forks_count": project.projectfork_set.filter(
                original_project=project
            ).count(),
        }
        for project in projects
    ]

    return JsonResponse(
        {"success": True, "projects": projects_data, "count": len(projects_data)}
    )


@login_required
@require_http_methods(["GET"])
def api_activity_feed(request):
    """GET /hub/api/activity/ — Recent activity feed."""
    user = request.user
    limit = int(request.GET.get("limit", 10))
    activities = Activity.objects.filter(user=user).order_by("-created_at")[:limit]

    activities_data = [
        {
            "id": activity.id,
            "activity_type": activity.activity_type,
            "description": activity.description,
            "created_at": activity.created_at.isoformat(),
            "metadata": activity.metadata or {},
        }
        for activity in activities
    ]

    return JsonResponse(
        {"success": True, "activities": activities_data, "count": len(activities_data)}
    )


@login_required
@require_http_methods(["GET"])
def api_issues(request):
    """GET /hub/api/issues/?state=open — Issues list for inline rendering."""
    from apps.infra.project_app.services.project_utils import get_current_project

    current_project = get_current_project(request, user=request.user)
    if not current_project:
        return JsonResponse(
            {"success": False, "error": NO_PROJECT_SELECTED}, status=400
        )

    state_filter = request.GET.get("state", "open")
    issues = current_project.issues.select_related(
        "author", "milestone"
    ).prefetch_related("labels")

    if state_filter == "open":
        issues = issues.filter(state="open")
    elif state_filter == "closed":
        issues = issues.filter(state="closed")

    issues = issues.order_by("-created_at")[:50]
    open_count = current_project.issues.filter(state="open").count()
    closed_count = current_project.issues.filter(state="closed").count()

    html = render_to_string(
        "my_projects_app/partials/issues_content.html",
        {
            "project": current_project,
            "can_comment": current_project.can_comment(request.user),
            "issues": issues,
            "open_count": open_count,
            "closed_count": closed_count,
            "state_filter": state_filter,
        },
        request=request,
    )
    return JsonResponse({"success": True, "html": html})


@login_required
@require_http_methods(["GET"])
def api_pulls(request):
    """GET /hub/api/pulls/?state=open — Pull requests list for inline rendering."""
    from apps.infra.project_app.models import PullRequest
    from apps.infra.project_app.services.project_utils import get_current_project

    current_project = get_current_project(request, user=request.user)
    if not current_project:
        return JsonResponse(
            {"success": False, "error": NO_PROJECT_SELECTED}, status=400
        )

    state_filter = request.GET.get("state", "open")
    queryset = PullRequest.objects.filter(project=current_project).select_related(
        "author"
    )

    if state_filter == "open":
        queryset = queryset.filter(state="open")
    elif state_filter == "closed":
        queryset = queryset.filter(state="closed")
    elif state_filter == "merged":
        queryset = queryset.filter(state="merged")

    prs = queryset.order_by("-created_at")[:50]
    open_count = PullRequest.objects.filter(
        project=current_project, state="open"
    ).count()
    closed_count = PullRequest.objects.filter(
        project=current_project, state="closed"
    ).count()
    merged_count = PullRequest.objects.filter(
        project=current_project, state="merged"
    ).count()

    html = render_to_string(
        "my_projects_app/partials/pulls_content.html",
        {
            "project": current_project,
            "prs": prs,
            "open_count": open_count,
            "closed_count": closed_count,
            "merged_count": merged_count,
            "state_filter": state_filter,
            "can_create": current_project.can_edit(request.user),
        },
        request=request,
    )
    return JsonResponse({"success": True, "html": html})


@login_required
@require_http_methods(["GET"])
def api_settings(request):
    """GET /hub/api/settings/ — Project settings for inline rendering."""
    from apps.infra.project_app.services.project_utils import get_current_project

    current_project = get_current_project(request, user=request.user)
    if not current_project:
        return JsonResponse(
            {"success": False, "error": NO_PROJECT_SELECTED}, status=400
        )

    html = render_to_string(
        "my_projects_app/partials/settings_content.html",
        {
            "project": current_project,
            "can_manage": current_project.can_manage(request.user),
        },
        request=request,
    )
    return JsonResponse({"success": True, "html": html})


@login_required
@require_http_methods(["POST"])
def api_select_project(request):
    """POST /hub/api/select-project/ — Select project, return workspace HTML."""
    from apps.infra.project_app.services.project_utils import set_current_project

    from .index import _add_file_browser_context

    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        return JsonResponse({"success": False, "error": UNREADABLE_REQUEST}, status=400)

    project_id = data.get("project_id")
    owner = data.get("owner")
    slug = data.get("slug")

    if not project_id and not (owner and slug):
        return JsonResponse({"success": False, "error": INCOMPLETE_REQUEST}, status=400)

    try:
        if owner and slug:
            project = Project.objects.get(owner__username=owner, slug=slug)
        else:
            project = Project.objects.get(id=project_id)
    except Project.DoesNotExist:
        return JsonResponse({"success": False, "error": PROJECT_NOT_FOUND}, status=404)

    if not project.can_view(request.user):
        return JsonResponse({"success": False, "error": NO_PERMISSION}, status=403)

    # browse=true means read-only view — do not switch the active project
    browse_only = bool(data.get("browse", False))
    if not browse_only:
        set_current_project(request, project)
        # Only set last_active_repository for projects the user owns
        if hasattr(request.user, "profile") and project.owner_id == request.user.id:
            request.user.profile.last_active_repository = project
            request.user.profile.save(update_fields=["last_active_repository"])

    context = {"project": project}

    # Check if user has this repo dev-installed (for the Dev Install button)
    if request.user.is_authenticated and project.is_app:
        from apps.workspace.apps_app.models import DevInstallation

        context["is_dev_installed"] = DevInstallation.objects.filter(
            user=request.user,
            source_owner=project.owner.username,
            source_repo=project.slug,
        ).exists()

    _add_file_browser_context(request, project, context)

    html = render_to_string(
        "my_projects_app/partials/project_workspace.html", context, request=request
    )
    return JsonResponse(
        {
            "success": True,
            "html": html,
            "project_id": project.id,
            "project_name": project.name,
            "project_slug": project.slug,
            "owner": project.owner.username,
        }
    )


@login_required
@require_http_methods(["POST"])
def api_set_active_project(request):
    """POST /hub/api/set-active-project/ — Persist active project without loading workspace."""
    from apps.infra.project_app.services.project_utils import set_current_project

    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        return JsonResponse({"success": False, "error": UNREADABLE_REQUEST}, status=400)

    project_id = data.get("project_id")
    if not project_id:
        return JsonResponse({"success": False, "error": INCOMPLETE_REQUEST}, status=400)

    try:
        project = Project.objects.get(id=project_id)
    except Project.DoesNotExist:
        return JsonResponse({"success": False, "error": PROJECT_NOT_FOUND}, status=404)

    if not project.can_view(request.user):
        return JsonResponse({"success": False, "error": NO_PERMISSION}, status=403)

    set_current_project(request, project)
    if hasattr(request.user, "profile") and project.owner_id == request.user.id:
        request.user.profile.last_active_repository = project
        request.user.profile.save(update_fields=["last_active_repository"])

    return JsonResponse(
        {
            "success": True,
            "project_id": str(project.id),
            "project_name": project.name,
            "project_slug": project.slug,
            "owner": project.owner.username,
        }
    )


@login_required
@require_http_methods(["GET"])
def api_projects_overview(request):
    """GET /hub/api/projects-overview/ — Project cards grid HTML."""
    user_projects = Project.objects.filter(owner=request.user).order_by("-updated_at")[
        :6
    ]
    projects_count = Project.objects.filter(owner=request.user).count()

    html = render_to_string(
        "my_projects_app/partials/projects_overview.html",
        {"user_projects": user_projects, "projects_count": projects_count},
        request=request,
    )
    return JsonResponse({"success": True, "html": html})


@login_required
@require_http_methods(["GET"])
def api_account_settings(request):
    """GET /hub/api/account-settings/ — Account settings partial for inline rendering."""
    from apps.infra.accounts_app.models import UserProfile

    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    html = render_to_string(
        "my_projects_app/partials/account_settings_content.html",
        {"profile": profile, "user": request.user},
        request=request,
    )
    return JsonResponse({"success": True, "html": html})


@login_required
@require_http_methods(["GET"])
def api_explore(request):
    """GET /hub/api/explore/?tab=repositories — Explore public repos and users."""
    tab = request.GET.get("tab", "repositories")
    context = {"tab": tab}

    if tab == "repositories":
        repositories = (
            Project.objects.filter(visibility="public")
            .annotate(star_count=Count("stars"))
            .select_related("owner")
            .order_by("-star_count", "-updated_at")[:20]
        )
        context["repositories"] = repositories

        # Pass set of already-installed dev apps for UI state
        try:
            from apps.workspace.apps_app.models import DevInstallation

            context["dev_installed_set"] = set(
                DevInstallation.objects.filter(user=request.user).values_list(
                    "source_owner", "source_repo"
                )
            )
        except Exception:
            context["dev_installed_set"] = set()
    elif tab == "users":
        users = (
            User.objects.filter(is_active=True)
            .exclude(username__startswith="visitor-")
            .annotate(
                repo_count=public_project_count(),
                follower_count=Count("followers", distinct=True),
            )
            .order_by("-follower_count", "-repo_count")[:20]
        )
        context["users"] = users
    elif tab == "groups":
        from apps.infra.organizations_app.models import Organization

        organizations = Organization.objects.annotate(
            member_count=Count("members")
        ).order_by("-member_count", "name")[:20]
        context["organizations"] = organizations

    html = render_to_string(
        "my_projects_app/partials/explore_content.html", context, request=request
    )
    return JsonResponse({"success": True, "html": html})


# EOF
