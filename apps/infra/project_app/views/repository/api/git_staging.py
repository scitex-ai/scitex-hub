#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Git staging operations API.

Provides endpoints for:
- Stage/unstage files
- Stage all / unstage all
"""

from __future__ import annotations

import json
import logging

from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from ....services.failed_answer import failed_json
from ....services.git_words import git_failed
from .file_ops_utils import (
    err_json,
    err_no_path,
    first_error,
    get_project_context,
)
from .git_utils import run_git_command

logger = logging.getLogger(__name__)


@require_http_methods(["POST"])
def api_git_stage(request, username, slug):
    """Stage files for commit."""
    try:
        project, project_path, error = get_project_context(request, username, slug)
        if error:
            return error

        data = json.loads(request.body)
        paths = data.get("paths", [])

        if not paths:
            return err_no_path()

        # Stage each file
        staged = []
        errors = []
        for path in paths:
            success, stdout, stderr = run_git_command(project_path, ["add", "--", path])
            if success:
                staged.append(path)
            else:
                errors.append(
                    {"path": path, "error": git_failed(stderr, project, what="add")}
                )

        return JsonResponse(
            {
                "success": len(errors) == 0,
                "staged": staged,
                "errors": errors,
                **first_error(errors),
                "message": (
                    f"Staged {len(staged)} file(s)" if staged else "No files staged"
                ),
            }
        )

    except json.JSONDecodeError:
        return err_json()
    except Exception:
        logger.exception("Error staging files")
        return failed_json()


@require_http_methods(["POST"])
def api_git_unstage(request, username, slug):
    """Unstage files (remove from staging area)."""
    try:
        project, project_path, error = get_project_context(request, username, slug)
        if error:
            return error

        data = json.loads(request.body)
        paths = data.get("paths", [])

        if not paths:
            return err_no_path()

        # Unstage each file
        unstaged = []
        errors = []
        for path in paths:
            success, stdout, stderr = run_git_command(
                project_path, ["reset", "HEAD", "--", path]
            )
            if success:
                unstaged.append(path)
            else:
                errors.append(
                    {"path": path, "error": git_failed(stderr, project, what="reset")}
                )

        return JsonResponse(
            {
                "success": len(errors) == 0,
                "unstaged": unstaged,
                "errors": errors,
                **first_error(errors),
                "message": (
                    f"Unstaged {len(unstaged)} file(s)"
                    if unstaged
                    else "No files unstaged"
                ),
            }
        )

    except json.JSONDecodeError:
        return err_json()
    except Exception:
        logger.exception("Error unstaging files")
        return failed_json()


@require_http_methods(["POST"])
def api_git_stage_all(request, username, slug):
    """Stage all changes."""
    try:
        project, project_path, error = get_project_context(request, username, slug)
        if error:
            return error

        success, stdout, stderr = run_git_command(project_path, ["add", "-A"])
        if not success:
            return JsonResponse(
                {
                    "success": False,
                    "error": git_failed(stderr, project, what="add"),
                },
                status=500,
            )

        return JsonResponse(
            {
                "success": True,
                "message": "All changes staged",
            }
        )

    except Exception:
        logger.exception("Error staging all")
        return failed_json()


@require_http_methods(["POST"])
def api_git_unstage_all(request, username, slug):
    """Unstage all changes."""
    try:
        project, project_path, error = get_project_context(request, username, slug)
        if error:
            return error

        success, stdout, stderr = run_git_command(project_path, ["reset", "HEAD"])
        if not success:
            return JsonResponse(
                {
                    "success": False,
                    "error": git_failed(stderr, project, what="reset"),
                },
                status=500,
            )

        return JsonResponse(
            {
                "success": True,
                "message": "All changes unstaged",
            }
        )

    except Exception:
        logger.exception("Error unstaging all")
        return failed_json()


# EOF
