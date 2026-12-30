"""
Project lookup utilities for supporting both user and organization ownership.

Provides helper functions to resolve projects from URLs like:
- /<username>/<slug>/ - User-owned projects
- /<org-slug>/<slug>/ - Organization-owned projects
"""

from django.contrib.auth.models import User
from django.http import Http404

from apps.infra.organizations_app.models import Organization
from apps.infra.project_app.models import Project


def project_at(projects, owner_identifier: str, slug: str):
    """The one of ``projects`` at ``/<owner_identifier>/<slug>/``, or ``None``.

    The owner is a user name first, then the slug of the organisation the
    project belongs to. Two members of an organisation may use the same name
    for a project there; the older one has the address.
    """
    found = projects.filter(owner__username=owner_identifier, slug=slug).first()
    if found is not None:
        return found
    return (
        projects.filter(org_owner__slug=owner_identifier, slug=slug)
        .order_by("created_at", "pk")
        .first()
    )


def get_project_by_owner_slug(owner_identifier: str, slug: str) -> Project:
    """The project at ``/<owner_identifier>/<slug>/`` (see :func:`project_at`).

    Raises:
        Http404: If project not found
    """
    project = project_at(Project.objects.all(), owner_identifier, slug)
    if project is None:
        raise Http404(f"Project '{owner_identifier}/{slug}' not found")
    return project


def get_owner_context(owner_identifier: str) -> dict:
    """
    Get context about the owner (user or organization).

    Returns:
        dict with keys:
            - owner_type: 'user' or 'organization'
            - owner: User or Organization instance
            - username: The identifier for URLs
    """
    # Try user first
    try:
        user = User.objects.get(username=owner_identifier)
        return {
            "owner_type": "user",
            "owner": user,
            "username": user.username,
        }
    except User.DoesNotExist:
        pass

    # Try organization
    try:
        org = Organization.objects.get(slug=owner_identifier)
        return {
            "owner_type": "organization",
            "owner": org,
            "username": org.slug,  # Use slug as "username" for URL consistency
        }
    except Organization.DoesNotExist:
        pass

    raise Http404(f"Owner '{owner_identifier}' not found")
