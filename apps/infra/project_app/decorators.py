"""
Decorators for project-based access control.
"""

from functools import wraps

from django.contrib import messages
from django.shortcuts import redirect
from django.utils.translation import gettext as _

from .models import Project


def project_required(view_func):
    """
    Decorator to ensure user has at least one project.

    If user has no projects, redirects to project creation page with helpful message.
    Must be used with @login_required.

    Usage:
        @login_required
        @project_required
        def my_view(request):
            ...
    """

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        # Check if user has any projects
        user_projects = Project.objects.filter(owner=request.user)

        if not user_projects.exists():
            messages.warning(
                request,
                _(
                    "You need to create a project first. Projects help organize your research work across Scholar, Writer, Code, and Viz modules."
                ),
            )
            return redirect("project_create")

        return view_func(request, *args, **kwargs)

    return wrapper


def project_access_required(view_func):
    """
    Decorator to check if user has access to a specific project.

    Expects username (or org-slug) and slug in kwargs.
    Checks visibility (public/private) and user permissions.

    Supports both:
    - User-owned projects: /<username>/<slug>/
    - Organization-owned projects: /<org-slug>/<slug>/

    Usage:
        @login_required
        @project_access_required
        def my_view(request, username, slug):
            project = request.project  # Available in request
            ...
    """

    @wraps(view_func)
    def wrapper(request, username, slug, *args, **kwargs):
        # Attach project to request for convenience
        request.project = visible_project_or_404(request, username, slug)

        return view_func(request, username, slug, *args, **kwargs)

    return wrapper


def visible_project_or_404(request, username, slug):
    """The project at ``/<username>/<slug>/`` if this request may view it.

    The one visibility rule for every ``/<owner>/<slug>/...`` page: a public
    project is visible to anyone, signed in or not; a private one only to its
    owner, its collaborators and staff. Anything else raises the SAME
    ``Http404`` as a project that does not exist, so a response never tells a
    stranger that a private project is there.
    """
    from django.http import Http404

    from apps.infra.project_app.utils.project_lookup import (
        get_project_by_owner_slug,
    )

    try:
        # Supports both user and organization ownership.
        project = get_project_by_owner_slug(username, slug)
    except Http404:
        raise Http404("Project not found") from None

    # A legacy project without the field has always been member-only, like a
    # private one; an unknown visibility value is visible to nobody.
    visibility = getattr(project, "visibility", "private")
    if visibility == "public":
        return project
    if visibility == "private" and is_project_member(request.user, project):
        return project
    raise Http404("Project not found")


def is_project_member(user, project) -> bool:
    """Whether ``user`` is the project's owner, a collaborator, or staff.

    A collaborator whose time-boxed (guest) access has expired is not one.
    """
    from apps.infra.project_app.models.repository.project import (
        active_membership_q,
    )

    return bool(
        user.is_authenticated
        and (
            project.owner == user
            or project.memberships.filter(active_membership_q(), user=user).exists()
            or user.is_staff
        )
    )
