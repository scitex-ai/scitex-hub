#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Dev App Project File CRUD API

Provides scoped file access for dev apps. All paths are validated to stay
within the current project directory. No path traversal allowed.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path, PurePosixPath

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from django.utils.translation import gettext

from apps.infra.project_app.services.failed_answer import (
    FILE_NOT_FOUND,
    FILE_NOT_READABLE,
    FOLDER_NOT_FOUND,
    INCOMPLETE_REQUEST,
    NOT_A_TEXT_FILE,
    PATH_NOT_ALLOWED,
    PROJECT_NOT_FOUND,
    UNREADABLE_REQUEST,
)
from apps.infra.platform_app.services.paths import is_within, resolve_within
from apps.infra.project_app.services import keys_in_changes
from apps.infra.project_app.services.filesystem.permissions import (
    in_vcs_metadata,
    is_vcs_metadata,
    get_user_data_root,
)
from apps.security import safe_log_field

logger = logging.getLogger(__name__)

_MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB


def _resolve_safe_path(project_dir: Path, rel_path: str) -> Path | None:
    """
    Resolve a relative path within project_dir, rejecting traversal attempts.

    Returns None if the path escapes project_dir.
    """
    if not isinstance(rel_path, str) or "\x00" in rel_path or "\\" in rel_path:
        return None
    pure = PurePosixPath(rel_path)
    if pure.is_absolute() or ".." in pure.parts:
        return None
    return resolve_within(project_dir, rel_path)


def _get_project_dir(request, project_slug: str) -> Path | None:
    """Get the project directory for the authenticated user."""

    from apps.infra.project_app.models import Project

    try:
        project = Project.objects.get(
            slug=project_slug,
            owner=request.user,
        )
    except Project.DoesNotExist:
        return None

    user_root = get_user_data_root(request.user)
    base = resolve_within(user_root, "proj")
    candidate = resolve_within(base, project.slug) if base is not None else None
    if candidate is not None and candidate.is_dir():
        return candidate
    return None


@login_required
@require_http_methods(["GET"])
def api_dev_file_read(request, owner, repo, project_slug):
    """
    GET /apps/dev/<owner>/<repo>/project/<project_slug>/files/?path=<rel_path>

    Read a file from the current project.
    """
    rel_path = request.GET.get("path", "")
    if not rel_path:
        return JsonResponse({"success": False, "error": INCOMPLETE_REQUEST}, status=400)

    project_dir = _get_project_dir(request, project_slug)
    if not project_dir:
        return JsonResponse({"success": False, "error": PROJECT_NOT_FOUND}, status=404)

    safe_path = _resolve_safe_path(project_dir, rel_path)
    if not safe_path:
        return JsonResponse({"success": False, "error": PATH_NOT_ALLOWED}, status=400)

    if in_vcs_metadata(project_dir, rel_path) or not safe_path.is_file():
        return JsonResponse({"success": False, "error": FILE_NOT_FOUND}, status=404)

    if safe_path.stat().st_size > _MAX_FILE_SIZE:
        return JsonResponse(
            {
                "success": False,
                "error": gettext("This file is too large to open here."),
            },
            status=413,
        )

    try:
        content = safe_path.read_bytes().decode("utf-8")
        return JsonResponse({"success": True, "content": content, "path": rel_path})
    except UnicodeDecodeError:
        # Replaced characters would be written back by an app that saves.
        return JsonResponse({"success": False, "error": NOT_A_TEXT_FILE}, status=415)
    except OSError:
        logger.exception("Failed to read dev project file %s", safe_log_field(rel_path))
        return JsonResponse({"success": False, "error": FILE_NOT_READABLE}, status=500)


@login_required
@require_http_methods(["POST"])
def api_dev_file_write(request, owner, repo, project_slug):
    """
    POST /apps/dev/<owner>/<repo>/project/<project_slug>/files/write/

    Body: {"path": "<rel_path>", "content": "<text>"}

    Write (create or overwrite) a file in the current project.
    """
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        return JsonResponse({"success": False, "error": UNREADABLE_REQUEST}, status=400)

    rel_path = data.get("path", "")
    content = data.get("content", "")

    if not rel_path:
        return JsonResponse({"success": False, "error": INCOMPLETE_REQUEST}, status=400)

    project_dir = _get_project_dir(request, project_slug)
    if not project_dir:
        return JsonResponse({"success": False, "error": PROJECT_NOT_FOUND}, status=404)

    safe_path = _resolve_safe_path(project_dir, rel_path)
    if not safe_path or in_vcs_metadata(project_dir, rel_path):
        return JsonResponse({"success": False, "error": PATH_NOT_ALLOWED}, status=400)

    if len(content.encode("utf-8")) > _MAX_FILE_SIZE:
        return JsonResponse(
            {
                "success": False,
                "error": gettext("This file is too large to save here."),
            },
            status=413,
        )

    try:
        keys_in_changes.check_save(safe_path, content)
        safe_path.parent.mkdir(parents=True, exist_ok=True)
        safe_path.write_text(content, encoding="utf-8")
        return JsonResponse({"success": True, "path": rel_path})
    except keys_in_changes.KeysInChange as stopped:
        return stopped.as_json()
    except OSError:
        logger.exception(
            "Failed to write dev project file %s", safe_log_field(rel_path)
        )
        return JsonResponse(
            {"success": False, "error": gettext("This file could not be saved.")},
            status=500,
        )


@login_required
@require_http_methods(["DELETE"])
def api_dev_file_delete(request, owner, repo, project_slug):
    """
    DELETE /apps/dev/<owner>/<repo>/project/<project_slug>/files/delete/?path=<rel_path>

    Delete a file from the current project.
    """
    rel_path = request.GET.get("path", "")
    if not rel_path:
        return JsonResponse({"success": False, "error": INCOMPLETE_REQUEST}, status=400)

    project_dir = _get_project_dir(request, project_slug)
    if not project_dir:
        return JsonResponse({"success": False, "error": PROJECT_NOT_FOUND}, status=404)

    safe_path = _resolve_safe_path(project_dir, rel_path)
    if not safe_path or in_vcs_metadata(project_dir, rel_path):
        return JsonResponse({"success": False, "error": PATH_NOT_ALLOWED}, status=400)

    if not safe_path.is_file():
        return JsonResponse({"success": False, "error": FILE_NOT_FOUND}, status=404)

    try:
        safe_path.unlink()
        return JsonResponse({"success": True, "path": rel_path})
    except OSError:
        logger.exception(
            "Failed to delete dev project file %s", safe_log_field(rel_path)
        )
        return JsonResponse(
            {"success": False, "error": gettext("This file could not be deleted.")},
            status=500,
        )


@login_required
@require_http_methods(["GET"])
def api_dev_file_list(request, owner, repo, project_slug):
    """
    GET /apps/dev/<owner>/<repo>/project/<project_slug>/files/list/?path=<rel_dir>

    List files in a project subdirectory (defaults to root).
    """
    rel_path = request.GET.get("path", ".")

    project_dir = _get_project_dir(request, project_slug)
    if not project_dir:
        return JsonResponse({"success": False, "error": PROJECT_NOT_FOUND}, status=404)

    safe_path = _resolve_safe_path(project_dir, rel_path)
    if not safe_path:
        return JsonResponse({"success": False, "error": PATH_NOT_ALLOWED}, status=400)

    if in_vcs_metadata(project_dir, rel_path) or not safe_path.is_dir():
        return JsonResponse({"success": False, "error": FOLDER_NOT_FOUND}, status=404)

    entries = []
    for item in sorted(safe_path.iterdir()):
        if not is_within(project_dir, item) or is_vcs_metadata(item):
            continue
        rel = str(item.relative_to(project_dir))
        entries.append(
            {
                "name": item.name,
                "path": rel,
                "type": "dir" if item.is_dir() else "file",
                "size": item.stat().st_size if item.is_file() else None,
            }
        )

    return JsonResponse({"success": True, "entries": entries, "path": rel_path})


# EOF
