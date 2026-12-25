#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""File Operations API - Basic CRUD (create, delete, rename, copy)."""

from __future__ import annotations

import json
import logging
import posixpath
import shutil

from django.http import JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from ....services import keys_in_changes, placing_files
from ....services.failed_answer import INCOMPLETE_REQUEST, failed_json
from ....services.filesystem.permissions import names_vcs_metadata
from .file_ops_utils import (
    err_exists,
    err_invalid_path,
    err_json,
    err_name_taken,
    err_no_path,
    err_not_found,
    get_project_context,
    git_auto_commit,
    stopped_guest,
    validate_change_path,
)

logger = logging.getLogger(__name__)


@require_http_methods(["POST"])
def api_file_create(request, username, slug):
    """Create a new file or directory."""
    try:
        project, project_path, error = get_project_context(request, username, slug)
        if error:
            return error

        data = json.loads(request.body)
        file_path = data.get("path", "").strip()
        item_type = data.get("type", "file")
        content = data.get("content", "")

        if not file_path:
            return err_no_path()

        if stopped := stopped_guest(request, project_path, file_path):
            return stopped

        full_path = validate_change_path(project_path, file_path)
        if not full_path:
            return err_invalid_path()

        if full_path.exists():
            return err_exists()

        if item_type != "directory":
            keys_in_changes.check_save(full_path, content)
        full_path.parent.mkdir(parents=True, exist_ok=True)
        if item_type == "directory":
            full_path.mkdir()
        else:
            with open(full_path, "x", encoding="utf-8") as new:
                new.write(content)

        git_auto_commit(project, project_path, file_path, "Created")
        item_name = "Directory" if item_type == "directory" else "File"
        return JsonResponse(
            {"success": True, "message": f"{item_name} created", "path": file_path}
        )

    except json.JSONDecodeError:
        return err_json()
    except keys_in_changes.KeysInChange as stopped:
        return stopped.as_json()
    except FileExistsError:
        return err_exists()
    except Exception as e:
        logger.error(f"Error creating file: {e}", exc_info=True)
        return failed_json()


@require_http_methods(["POST"])
def api_file_delete(request, username, slug):
    """Delete a file or directory."""
    try:
        project, project_path, error = get_project_context(request, username, slug)
        if error:
            return error

        data = json.loads(request.body)
        file_path = data.get("path", "").strip()

        if not file_path:
            return err_no_path()

        if stopped := stopped_guest(request, project_path, file_path):
            return stopped

        full_path = validate_change_path(project_path, file_path)
        if not full_path:
            return err_invalid_path()

        if not full_path.exists():
            return err_not_found()

        if full_path.is_dir():
            shutil.rmtree(full_path)
        else:
            full_path.unlink()

        git_auto_commit(project, project_path, file_path, "Deleted")
        return JsonResponse(
            {"success": True, "message": "Deleted successfully", "path": file_path}
        )

    except json.JSONDecodeError:
        return err_json()
    except Exception as e:
        logger.error(f"Error deleting file: {e}", exc_info=True)
        return failed_json()


@require_http_methods(["POST"])
def api_file_rename(request, username, slug):
    """Rename a file or directory."""
    try:
        project, project_path, error = get_project_context(request, username, slug)
        if error:
            return error

        data = json.loads(request.body)
        old_path = data.get("old_path", "").strip()
        new_name = data.get("new_name", "").strip()

        if not old_path or not new_name:
            return JsonResponse(
                {"success": False, "error": INCOMPLETE_REQUEST},
                status=400,
            )

        if "/" in new_name or "\\" in new_name:
            return JsonResponse(
                {"success": False, "error": _("A name cannot contain a slash.")},
                status=400,
            )

        renamed = posixpath.join(posixpath.dirname(old_path), new_name)
        if stopped := stopped_guest(request, project_path, old_path, renamed):
            return stopped

        old_full_path = validate_change_path(project_path, old_path)
        if not old_full_path:
            return err_invalid_path()

        if not old_full_path.exists():
            return err_not_found()

        if names_vcs_metadata(new_name):
            return err_invalid_path()

        new_full_path = old_full_path.parent / new_name
        new_path = str(new_full_path.relative_to(project_path))

        if new_full_path.exists():
            return err_name_taken()

        placing_files.move_new(project_path, old_full_path, new_full_path)
        git_auto_commit(project, project_path, new_path, "Renamed")

        return JsonResponse(
            {
                "success": True,
                "message": "Renamed successfully",
                "old_path": old_path,
                "new_path": new_path,
            }
        )

    except json.JSONDecodeError:
        return err_json()
    except FileExistsError:
        return err_name_taken()
    except Exception as e:
        logger.error(f"Error renaming file: {e}", exc_info=True)
        return failed_json()


@require_http_methods(["POST"])
def api_file_copy(request, username, slug):
    """Copy a file or directory."""
    try:
        project, project_path, error = get_project_context(request, username, slug)
        if error:
            return error

        data = json.loads(request.body)
        source_path = data.get("source_path", "").strip()
        dest_path = data.get("dest_path", "").strip()

        if not source_path or not dest_path:
            return JsonResponse(
                {"success": False, "error": INCOMPLETE_REQUEST},
                status=400,
            )

        if stopped := stopped_guest(request, project_path, source_path, dest_path):
            return stopped

        source_full = validate_change_path(project_path, source_path)
        dest_full = validate_change_path(project_path, dest_path)

        if not source_full or not dest_full:
            return err_invalid_path()

        if not source_full.exists():
            return err_not_found()

        if dest_full.exists():
            return err_exists()

        dest_full.parent.mkdir(parents=True, exist_ok=True)
        if source_full.is_dir():
            shutil.copytree(source_full, dest_full)
        else:
            placing_files.copy_new(project_path, source_full, dest_full)

        git_auto_commit(project, project_path, dest_path, "Copied")

        return JsonResponse(
            {
                "success": True,
                "message": "Copied successfully",
                "source_path": source_path,
                "dest_path": dest_path,
            }
        )

    except json.JSONDecodeError:
        return err_json()
    except FileExistsError:
        return err_exists()
    except Exception as e:
        logger.error(f"Error copying file: {e}", exc_info=True)
        return failed_json()


# EOF
