"""
Issue list view for SciTeX projects
"""

import logging

from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import render

from apps.infra.project_app.services import project_git
from apps.infra.project_app.utils.project_lookup import get_project_by_owner_slug

logger = logging.getLogger(__name__)


def issues_list(request, username, slug):
    """
    List all issues for a project with filtering
    Similar to GitHub issues list

    Supports both user-owned and organization-owned projects.
    """
    project = get_project_by_owner_slug(username, slug)

    # Check permissions
    if not project.can_view(request.user):
        raise Http404("Project not found")

    # Base queryset
    issues = project.issues.select_related(
        "author", "milestone", "closed_by"
    ).prefetch_related("labels", "assignees")

    # Filtering
    state_filter = request.GET.get("state", "open")  # open, closed, all
    if state_filter == "open":
        issues = issues.filter(state="open")
    elif state_filter == "closed":
        issues = issues.filter(state="closed")

    # Label filter
    label_filter = request.GET.getlist("label")
    if label_filter:
        for label in label_filter:
            issues = issues.filter(labels__name=label)

    # Assignee filter
    assignee_filter = request.GET.get("assignee")
    if assignee_filter:
        if assignee_filter == "none":
            issues = issues.filter(assignees__isnull=True)
        else:
            issues = issues.filter(assignees__username=assignee_filter)

    # Milestone filter
    milestone_filter = request.GET.get("milestone")
    if milestone_filter:
        if milestone_filter == "none":
            issues = issues.filter(milestone__isnull=True)
        else:
            issues = issues.filter(milestone__title=milestone_filter)

    # Author filter
    author_filter = request.GET.get("author")
    if author_filter:
        issues = issues.filter(author__username=author_filter)

    # Search
    search_query = request.GET.get("q", "").strip()
    if search_query:
        issues = issues.filter(
            Q(title__icontains=search_query) | Q(description__icontains=search_query)
        )

    # Sorting
    sort = request.GET.get("sort", "newest")
    if sort == "newest":
        issues = issues.order_by("-created_at")
    elif sort == "oldest":
        issues = issues.order_by("created_at")
    elif sort == "most_commented":
        issues = issues.annotate(comment_count=Count("comments")).order_by(
            "-comment_count"
        )
    elif sort == "recently_updated":
        issues = issues.order_by("-updated_at")

    # Pagination
    paginator = Paginator(issues, 25)  # 25 issues per page
    page_number = request.GET.get("page", 1)
    page_obj = paginator.get_page(page_number)

    # Get labels and milestones for filtering UI
    labels = project.issue_labels.all()
    milestones = project.issue_milestones.filter(state="open")

    # Get issue templates for new issue dropdown
    issue_templates = project.issue_templates.filter(is_active=True).order_by("order")

    # Count statistics
    open_count = project.issues.filter(state="open").count()
    closed_count = project.issues.filter(state="closed").count()

    # Get branches for branch selector
    from apps.infra.project_app.services.project_filesystem import (
        get_project_filesystem_manager,
    )

    manager = get_project_filesystem_manager(project.owner)
    project_path = manager.get_project_root_path(project)

    branches = []
    current_branch = project.current_branch or "develop"
    if project_path and project_path.exists():
        try:
            result = project_git.run(
                ["git", "branch", "-a"],
                cwd=project_path,
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                for line in result.stdout.split("\n"):
                    if line.strip():
                        # Remove * prefix and remotes/origin/ prefix
                        branch = line.replace("*", "").strip()
                        branch = branch.replace("remotes/origin/", "")
                        if branch and branch not in branches:
                            branches.append(branch)
                        # Check if this is the current branch
                        if line.startswith("*"):
                            current_branch = branch
        except Exception as e:
            logger.debug(f"Error getting branches: {e}")

    if not branches:
        branches = [current_branch]

    context = {
        "project": project,
        "can_comment": project.can_comment(request.user),
        "issues": page_obj,
        "labels": labels,
        "milestones": milestones,
        "open_count": open_count,
        "closed_count": closed_count,
        "state_filter": state_filter,
        "search_query": search_query,
        "sort": sort,
        "current_filters": {
            "label": label_filter,
            "assignee": assignee_filter,
            "milestone": milestone_filter,
            "author": author_filter,
        },
        "branches": branches,
        "current_branch": current_branch,
        "issue_templates": issue_templates,
    }

    return render(request, "project_app/issues/list.html", context)
