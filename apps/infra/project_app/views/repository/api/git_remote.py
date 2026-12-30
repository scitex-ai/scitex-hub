#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Git remote operations API.

Provides endpoints for:
- Push to remote
- Pull from remote
"""

from __future__ import annotations

import logging

from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from ....services.failed_answer import failed_json
from ....services.git_words import git_failed
from .file_ops_utils import get_project_context
from .git_utils import run_git_command

logger = logging.getLogger(__name__)


@require_http_methods(["POST"])
def api_git_push(request, username, slug):
    """Push commits to remote."""
    try:
        project, project_path, error = get_project_context(request, username, slug)
        if error:
            return error

        success, stdout, stderr = run_git_command(
            project_path, ["push", "origin", "HEAD"], timeout=60
        )

        if success:
            return JsonResponse({"success": True, "message": "Pushed to remote"})
        else:
            return JsonResponse(
                {
                    "success": False,
                    "error": git_failed(stderr, project, what="push"),
                },
                status=500,
            )

    except Exception:
        logger.exception("Error pushing")
        return failed_json()


@require_http_methods(["POST"])
def api_git_pull(request, username, slug):
    """Pull from remote."""
    try:
        project, project_path, error = get_project_context(request, username, slug)
        if error:
            return error

        success, stdout, stderr = run_git_command(
            project_path, ["pull", "--ff-only"], timeout=60
        )

        if success:
            return JsonResponse({"success": True, "message": "Pulled from remote"})
        else:
            return JsonResponse(
                {
                    "success": False,
                    "error": git_failed(f"{stderr}\n{stdout}", project, what="pull"),
                },
                status=500,
            )

    except Exception:
        logger.exception("Error pulling")
        return failed_json()


# EOF
