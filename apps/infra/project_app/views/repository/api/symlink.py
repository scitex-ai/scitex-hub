#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2025-11-29 (auto-generated)"
# File: /home/ywatanabe/proj/scitex-hub/apps/project_app/views/repository/api/symlink.py
# ----------------------------------------
"""
Symlink Management API

This module contains API endpoints for creating and managing symlinks.
"""

from __future__ import annotations
import json
import logging
import os
from pathlib import Path

from django.shortcuts import get_object_or_404
from django.contrib.auth.models import User
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from django.utils.translation import gettext

from ....models import Project
from ....services.failed_answer import (
    FILE_NOT_FOUND,
    INCOMPLETE_REQUEST,
    NAME_TAKEN,
    NO_PERMISSION,
    PATH_NOT_ALLOWED,
    PROJECT_FOLDER_NOT_FOUND,
    UNREADABLE_REQUEST,
    failed_json,
)
from .file_ops_utils import err_invalid_path
from .permissions import check_project_write_access

logger = logging.getLogger(__name__)


@require_http_methods(["POST"])
def api_create_symlink(request, username, slug):
    """
    API endpoint to create a symlink in the project repository.
    Creates relative symlinks for cross-module references.

    POST data:
        source: Path to source file (relative to project root)
        target: Path where symlink should be created (relative to project root)
    """
    user = get_object_or_404(User, username=username)
    project = get_object_or_404(Project, slug=slug, owner=user)

    # Only owner and collaborators can create symlinks
    if not check_project_write_access(request, project):
        return JsonResponse({"success": False, "error": NO_PERMISSION}, status=403)

    # Parse request body
    try:
        data = json.loads(request.body)
        source_path = data.get("source", "").strip()
        target_path = data.get("target", "").strip()
    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": UNREADABLE_REQUEST}, status=400)

    if not source_path or not target_path:
        return JsonResponse(
            {"success": False, "error": INCOMPLETE_REQUEST},
            status=400,
        )

    # Get project directory
    from apps.infra.project_app.services.project_filesystem import (
        get_project_filesystem_manager,
    )

    manager = get_project_filesystem_manager(project.owner)
    project_root = manager.get_project_root_path(project)

    if not project_root or not project_root.exists():
        return JsonResponse(
            {"success": False, "error": PROJECT_FOLDER_NOT_FOUND}, status=404
        )

    # Resolve full paths
    source_full = (project_root / source_path).resolve()
    target_full = (project_root / target_path).resolve()

    # Security check: component-wise containment for BOTH paths, not a string
    # prefix match. A symlink is a PERSISTENT escape hatch that survives any
    # later code fix, so this guard must be exact. Ownership is already
    # enforced by get_object_or_404(Project, slug, owner=user) +
    # check_project_write_access above.
    from ....services.filesystem.permissions import (
        in_vcs_metadata,
        validate_path_in_project,
    )

    # A link that leads into .git would open it for later changes.
    if any(in_vcs_metadata(project_root, path) for path in (source_path, target_path)):
        return JsonResponse({"success": False, "error": PATH_NOT_ALLOWED}, status=400)

    if not (
        validate_path_in_project(project_root, source_full)
        and validate_path_in_project(project_root, target_full)
    ):
        return JsonResponse(
            {"success": False, "error": PATH_NOT_ALLOWED},
            status=400,
        )

    # The same once more on the plain paths, right where they are used.
    inside = os.path.realpath(project_root) + os.sep
    source_real = os.path.realpath(source_full)
    if not source_real.startswith(inside):
        return err_invalid_path()
    target_real = os.path.realpath(target_full)
    if not target_real.startswith(inside):
        return err_invalid_path()
    source_full, target_full = Path(source_real), Path(target_real)

    # Check source exists
    if not source_full.exists():
        return JsonResponse(
            {"success": False, "error": FILE_NOT_FOUND},
            status=404,
        )

    # Check target doesn't already exist
    if target_full.exists():
        return JsonResponse(
            {"success": False, "error": NAME_TAKEN},
            status=400,
        )

    # Calculate relative path from target to source
    try:
        relative_source = os.path.relpath(source_full, target_full.parent)
    except ValueError:
        return JsonResponse(
            {
                "success": False,
                "error": gettext("A link cannot be made between these two places."),
            },
            status=400,
        )

    # Create symlink
    try:
        target_full.parent.mkdir(parents=True, exist_ok=True)
        target_full.symlink_to(relative_source)
        logger.info(
            f"Created symlink: {target_path} -> {relative_source} "
            f"(project: {project.slug}, user: {request.user.username})"
        )

        return JsonResponse(
            {
                "success": True,
                "source": source_path,
                "target": target_path,
                "relative_link": relative_source,
            }
        )
    except OSError:
        logger.exception("Failed to create symlink")
        return failed_json()


# EOF
