#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2025-11-29 (auto-generated)"
# File: /home/ywatanabe/proj/scitex-hub/apps/project_app/views/api/name_availability.py
# ----------------------------------------
"""
Name Availability API Views

This module contains API endpoints for checking project name availability.
Enforces strict 1:1 mapping: Local ↔ Django ↔ Gitea.
"""

from __future__ import annotations

import logging

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from ...models import Project

logger = logging.getLogger(__name__)


# ============================================================================
# Name Availability API
# ============================================================================


@login_required
@require_http_methods(["GET"])
def api_check_name_availability(request):
    """
    API endpoint to check if project name is available.

    Enforces strict 1:1 mapping: Local ↔ Django ↔ Gitea
    A name is only available if it's free in BOTH Django AND Gitea.
    """
    name = request.GET.get("name", "")
    project_type = request.GET.get("project_type", "local").strip()

    if not name:
        return JsonResponse(
            {"available": False, "message": _("Project name is required")}
        )

    valid, error = Project.validate_repository_name(name)
    if not valid:
        from scitex_hub.project._naming import RESERVED_NAMES

        # The shared CLI validator is independent of Django. Its fixed
        # messages are catalog keys, except for the name in a reserved URL.
        message = (
            _("'%(name)s' is reserved. Choose another project name.") % {"name": name}
            if name.lower() in RESERVED_NAMES
            else _(error)
        )
        return JsonResponse({"available": False, "message": message})

    # Check 1: Django database (name must be unique per user)
    exists_in_django = Project.objects.filter(name=name, owner=request.user).exists()
    if exists_in_django:
        return JsonResponse(
            {
                "available": False,
                "message": _('You already have a project named "%(name)s"')
                % {"name": name},
            }
        )

    # Check 2: Gitea repository (enforce 1:1 mapping)
    # Skip for remote projects — they don't use Gitea
    if project_type != "remote":
        from django.utils.text import slugify

        slug = slugify(name)

        unchecked = False
        try:
            from apps.infra.gitea_app.api_client import GiteaAPIError, GiteaClient

            client = GiteaClient()

            try:
                existing_repo = client.get_repository(
                    owner=request.user.username, repo=slug
                )
                if existing_repo:
                    return JsonResponse(
                        {
                            "available": False,
                            "message": _(
                                'Repository "%(name)s" already exists in Gitea. If this is an old project, please contact support to clean it up.'
                            )
                            % {"name": name},
                        }
                    )
            except GiteaAPIError as e:
                if e.status_code != 404:
                    logger.warning(f"Gitea check failed for {name}: {e}")
                    unchecked = True
        except Exception as e:
            logger.warning(f"Gitea availability check failed: {e}")
            unchecked = True

        # Check 3: the working tree. A folder no project owns -- what a failed
        # creation used to leave -- does not block the name: creating moves it
        # aside first (project_creation.find_leftover / move_leftover_aside).
        # Say so, rather than call the name simply free (hub#1274).
        from ...services.project_creation import find_leftover

        leftover = find_leftover(request.user, slug) is not None
        if unchecked or leftover:
            result = {"available": True}
            message = _('"%(name)s" is available') % {"name": name}
            if unchecked:
                result["unchecked"] = True
                message = _(
                    "Could not verify this name. It will be checked when you create the project."
                )
            if leftover:
                result["leftover"] = True
                message += " " + _(
                    "Files left by an earlier unfinished attempt will be moved aside when you create it."
                )
            return JsonResponse({**result, "message": message})

    return JsonResponse(
        {"available": True, "message": _('"%(name)s" is available') % {"name": name}}
    )


# EOF
