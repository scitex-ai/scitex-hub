#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bundle Extraction API

This module contains API endpoints for extracting .figz and .pltz bundles.
"""

from __future__ import annotations
import json
import logging
import os
import zipfile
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
from .permissions import check_project_write_access

logger = logging.getLogger(__name__)


@require_http_methods(["POST"])
def api_extract_bundle(request, username, slug):
    """
    API endpoint to extract a .figz or .pltz bundle file to a directory.

    POST data:
        bundle_path: Path to bundle file (relative to project root)
        output_path: Path where bundle should be extracted (relative to project root)
    """
    user = get_object_or_404(User, username=username)
    project = get_object_or_404(Project, slug=slug, owner=user)

    # Only owner and collaborators can extract bundles
    if not check_project_write_access(request, project):
        return JsonResponse({"success": False, "error": NO_PERMISSION}, status=403)

    # Parse request body
    try:
        data = json.loads(request.body)
        bundle_path = data.get("bundle_path", "").strip()
        output_path = data.get("output_path", "").strip()
    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": UNREADABLE_REQUEST}, status=400)

    if not bundle_path or not output_path:
        return JsonResponse(
            {
                "success": False,
                "error": INCOMPLETE_REQUEST,
            },
            status=400,
        )

    # Validate file extension
    if not (bundle_path.endswith(".figz") or bundle_path.endswith(".pltz")):
        return JsonResponse(
            {
                "success": False,
                "error": gettext("Only .figz and .pltz files can be unpacked."),
            },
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

    # Security check: component-wise containment for BOTH paths, not a string
    # prefix match. The sink below includes shutil.rmtree(output_full), so a
    # prefix escape is a cross-tenant DESTRUCTIVE primitive.
    from ....services.filesystem.permissions import (
        in_vcs_metadata,
        names_vcs_metadata,
    )

    if "\0" in bundle_path + output_path or in_vcs_metadata(project_root, output_path):
        return JsonResponse({"success": False, "error": PATH_NOT_ALLOWED}, status=400)

    # Links are followed first; then both have to lie below the project.
    root = os.path.realpath(project_root)
    bundle = os.path.realpath(os.path.join(root, bundle_path))
    output = os.path.realpath(os.path.join(root, output_path))
    outside = JsonResponse(
        {"success": False, "error": PATH_NOT_ALLOWED},
        status=400,
    )
    if not bundle.startswith(root + os.sep):
        return outside
    if not output.startswith(root + os.sep):
        return outside
    bundle_full, output_full = Path(bundle), Path(output)

    # Check bundle file exists
    if not bundle_full.exists():
        return JsonResponse(
            {"success": False, "error": FILE_NOT_FOUND},
            status=404,
        )

    # Check bundle is a valid zip file
    if not zipfile.is_zipfile(bundle_full):
        return JsonResponse(
            {
                "success": False,
                "error": gettext("This bundle is damaged and cannot be unpacked."),
            },
            status=400,
        )

    # Check output doesn't already exist
    if output_full.exists():
        return JsonResponse(
            {
                "success": False,
                "error": NAME_TAKEN,
            },
            status=400,
        )

    # Extract the bundle
    try:
        with zipfile.ZipFile(bundle_full, "r") as zip_ref:
            # Security: check for path traversal in zip
            for name in zip_ref.namelist():
                if name.startswith("/") or ".." in name or names_vcs_metadata(name):
                    return JsonResponse(
                        {
                            "success": False,
                            "error": gettext(
                                "This bundle is damaged and cannot be unpacked."
                            ),
                        },
                        status=400,
                    )

            output_full.mkdir(parents=True, exist_ok=True)
            zip_ref.extractall(output_full)

        logger.info(
            f"Extracted bundle: {bundle_path} -> {output_path} "
            f"(project: {project.slug}, user: {request.user.username})"
        )

        return JsonResponse(
            {
                "success": True,
                "bundle_path": bundle_path,
                "output_path": output_path,
            }
        )
    except zipfile.BadZipFile:
        logger.exception("Invalid zip file")
        return JsonResponse(
            {
                "success": False,
                "error": gettext("This bundle is damaged and cannot be unpacked."),
            },
            status=400,
        )
    except OSError:
        logger.exception("Failed to extract bundle")
        # Clean up partial extraction
        if output_full.exists():
            import shutil

            shutil.rmtree(output_full, ignore_errors=True)
        return failed_json()


# EOF
