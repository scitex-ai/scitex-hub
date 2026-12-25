#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""File Operations API - Utility Functions."""

from __future__ import annotations

import logging
from pathlib import Path

from django.http import JsonResponse

from apps.infra.platform_app.services.paths import resolve_within

from ....models import Project
from ....services import guest_writing
from ....services.failed_answer import (
    FILE_NOT_FOUND,
    NAME_TAKEN,
    NO_FILE_CHOSEN,
    NO_PERMISSION,
    PATH_NOT_ALLOWED,
    PROJECT_FOLDER_NOT_FOUND,
    PROJECT_NOT_FOUND,
    UNREADABLE_REQUEST,
)
from ....services.filesystem.permissions import in_vcs_metadata
from .permissions import check_project_read_access, check_project_write_access

logger = logging.getLogger(__name__)


def _refusal(words, status: int, **more) -> JsonResponse:
    return JsonResponse({"success": False, "error": words, **more}, status=status)


# Made for each answer, so that they are in the language of the request.


def err_permission() -> JsonResponse:
    return _refusal(NO_PERMISSION, 403)


def err_json() -> JsonResponse:
    return _refusal(UNREADABLE_REQUEST, 400)


def err_no_path() -> JsonResponse:
    return _refusal(NO_FILE_CHOSEN, 400)


def err_invalid_path() -> JsonResponse:
    return _refusal(PATH_NOT_ALLOWED, 400)


def stopped_guest(request, project_path, *paths: str) -> JsonResponse | None:
    """The refusal when a guest may not change one of *paths*, else ``None``."""
    if guest_writing.refuses(request.user, project_path, *paths):
        return _refusal(guest_writing.REFUSED, 403)
    return None


def err_not_found() -> JsonResponse:
    return _refusal(FILE_NOT_FOUND, 404)


def err_no_project() -> JsonResponse:
    return _refusal(PROJECT_NOT_FOUND, 404)


def err_no_project_folder() -> JsonResponse:
    return _refusal(PROJECT_FOLDER_NOT_FOUND, 404)


def err_exists() -> JsonResponse:
    """The name is taken. File trees read this and try the next name.

    They ask for ``code``; the file tree of scitex-ui still looks for the words
    "already exists", so these stay as they are, in English.
    """
    return _refusal("File already exists", 400, code="exists")


def err_name_taken() -> JsonResponse:
    """The new name of a file is taken: a person reads this and chooses."""
    return _refusal(NAME_TAKEN, 400, code="exists")


def first_error(errors: list[dict]) -> dict:
    """``{"error": ...}`` for the page, when some of the files failed."""
    if not errors:
        return {}
    return {"error": f"{errors[0]['path']}: {errors[0]['error']}"}


def get_project_context(request, username, slug, *, change: bool = True):
    """Get the project, for a change or only to look at it.

    Returns (project, project_path, error).
    """
    project = Project.objects.filter(slug=slug, owner__username=username).first()
    if project is None:
        return None, None, err_no_project()

    allowed = check_project_write_access if change else check_project_read_access
    if not allowed(request, project):
        return None, None, err_permission()

    project_path = get_project_path(project)
    if not project_path or not project_path.exists():
        return None, None, err_no_project_folder()

    return project, project_path, None


def get_project_path(project):
    """Get the filesystem path for a project."""
    from apps.infra.project_app.services.project_service_manager import (
        ProjectServiceManager,
    )

    service_manager = ProjectServiceManager(project)
    return service_manager.get_project_path()


def validate_path(project_path: Path, file_path: str) -> Path | None:
    """
    Validate that file_path is within project_path.

    Returns resolved path or None if invalid.

    Uses the canonical component-wise ``resolve_within`` barrier, NOT a string
    prefix match: `project_path / "../proj-other/secret"` string-prefix-matches
    project_path and would otherwise escape into a sibling tenant's project.

    This is the sole containment validator for the file_ops_crud and
    file_ops_transfer endpoints (create/delete/rename/copy/move/upload), whose
    sinks include Path.unlink, shutil.move and shutil.rmtree. Ownership is
    enforced separately by get_project_context() above.
    """
    if Path(file_path).is_absolute():
        return None
    return resolve_within(project_path, file_path)


def validate_change_path(project_path: Path, file_path: str) -> Path | None:
    """:func:`validate_path` for a change: never inside ``.git`` and the like."""
    if in_vcs_metadata(project_path, file_path):
        return None
    return validate_path(project_path, file_path)


def git_auto_commit(project, project_path, file_path, action):
    """
    Auto-commit disabled - users should commit manually when ready.

    This function is kept as a no-op for backward compatibility.
    Git tracks changes but doesn't auto-commit, so git gutter shows modifications.
    """
    pass  # Auto-commit disabled


# EOF
