#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2025-11-29 (auto-generated)"
# File: /home/ywatanabe/proj/scitex-hub/apps/project_app/views/api/project_crud.py
# ----------------------------------------
"""
Project CRUD API Views

This module contains API endpoints for project CRUD operations.
"""

from __future__ import annotations

import json
import logging

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_http_methods

from apps.infra.project_app.services.failed_answer import told

from ...models import Project

logger = logging.getLogger(__name__)

# ============================================================================
# Project CRUD APIs
# ============================================================================


@login_required
@require_http_methods(["GET"])
def api_project_list(request):
    """API endpoint for project list"""
    projects = Project.objects.filter(owner=request.user).values(
        "id", "name", "description", "created_at", "updated_at"
    )
    return JsonResponse({"projects": list(projects)})


@login_required
@require_http_methods(["POST"])
def api_project_create(request):
    """API endpoint for project creation"""
    try:
        data = json.loads(request.body)
        name = data.get("name", "")
        description = data.get("description", "").strip()

        valid, error = Project.validate_repository_name(name)
        if not valid:
            return JsonResponse({"success": False, "error": error}, status=400)

        from apps.infra.project_app.views.projects.create_helpers import (
            generate_unique_slug,
        )

        slug = generate_unique_slug(name, request.user)

        project = Project.objects.create(
            name=name,
            slug=slug,
            description=description,
            owner=request.user,
        )

        return JsonResponse(
            {
                "success": True,
                "project_id": project.pk,
                "slug": project.slug,
                "owner": project.owner.username,
                "message": f'Project "{project.name}" created successfully',
            }
        )

    except Exception as e:
        logger.exception("api_project_create failed")
        return JsonResponse({"success": False, "error": told(e)})


@login_required
@require_http_methods(["GET"])
def api_project_detail(request, pk):
    """API endpoint for project detail"""
    try:
        project = get_object_or_404(Project, pk=pk, owner=request.user)
        data = {
            "id": project.id,
            "name": project.name,
            "description": project.description,
            "progress": project.progress,
            "created_at": project.created_at.isoformat(),
            "updated_at": project.updated_at.isoformat(),
        }
        return JsonResponse({"success": True, "project": data})
    except Exception as e:
        logger.exception("api_project_detail failed")
        return JsonResponse({"success": False, "error": told(e)})


# EOF
