#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Common utilities for project API views."""

from __future__ import annotations

import logging

from django.http import JsonResponse

from apps.infra.project_app.models import Project
from apps.infra.project_app.services.failed_answer import PROJECT_NOT_FOUND

logger = logging.getLogger(__name__)


def get_project_with_access(
    request, username: str, slug: str
) -> tuple[Project | None, JsonResponse | None]:
    """
    Get project and check if user has access.

    Returns:
        Tuple of (project, None) if access granted, or (None, error_response) if denied.
    """
    project = (
        Project.objects.for_user(request.user)
        .filter(slug=slug, owner__username=username)
        .first()
    )
    if project is None:  # not there, or not for this person: one answer
        return None, JsonResponse(
            {"success": False, "error": PROJECT_NOT_FOUND}, status=404
        )

    return project, None


def error_response(message: str, status: int = 400) -> JsonResponse:
    """Return a JSON error response."""
    return JsonResponse({"success": False, "error": message}, status=status)


# EOF
