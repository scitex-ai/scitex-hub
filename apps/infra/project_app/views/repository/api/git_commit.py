#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Git commit and discard operations API.

Provides endpoints for:
- Commit staged changes
- Discard changes
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from pathlib import Path

from django.contrib.auth.models import User
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_http_methods

from ....models import Project
from ....services import keys_in_changes
from ....services.filesystem.permissions import (
    in_vcs_metadata,
    is_vcs_metadata,
    names_vcs_metadata,
)
from .file_ops_utils import validate_path
from .git_utils import get_project_path, git_identity_env, run_git_command
from .permissions import check_project_write_access

logger = logging.getLogger(__name__)


def _entry_in_project(project_path, path):
    """The file or folder *path* names inside the project, or None.

    Its folder is resolved, the entry itself is not: discarding a new link
    removes the link and leaves what it points to.
    """
    name = Path(path).name
    if name in ("", "..") or "\x00" in path:
        return None
    folder = validate_path(project_path, str(Path(path).parent))
    if folder is None:
        return None
    root = os.path.realpath(project_path)
    entry = os.path.normpath(os.path.join(os.path.realpath(folder), name))
    if not entry.startswith(root + os.sep):
        return None
    entry = Path(entry)
    # What git cannot restore is deleted: never .git, or something inside it.
    relative = entry.relative_to(root)
    if (
        names_vcs_metadata(relative)
        or is_vcs_metadata(entry)
        or in_vcs_metadata(root, relative.parent)
    ):
        return None
    return entry


@require_http_methods(["POST"])
def api_git_discard(request, username, slug):
    """Discard changes to files (revert to last commit)."""
    try:
        user = get_object_or_404(User, username=username)
        project = get_object_or_404(Project, slug=slug, owner=user)

        if not check_project_write_access(request, project):
            return JsonResponse(
                {"success": False, "error": "Permission denied"}, status=403
            )

        data = json.loads(request.body)
        paths = data.get("paths", [])

        if not paths:
            return JsonResponse(
                {"success": False, "error": "No paths specified"}, status=400
            )

        project_path = get_project_path(project)
        if not project_path or not project_path.exists():
            return JsonResponse(
                {"success": False, "error": "Project directory not found"}, status=404
            )

        # Discard changes for each file
        discarded = []
        errors = []
        for path in paths:
            full_path = _entry_in_project(project_path, path)
            if full_path is None:
                errors.append({"path": path, "error": "Invalid path"})
                continue
            file_exists = full_path.exists() or full_path.is_symlink()

            # Try to restore from HEAD
            success, stdout, stderr = run_git_command(
                project_path, ["restore", "--source=HEAD", "--", path]
            )

            if success:
                discarded.append(path)
            else:
                # git restore failed - check if it's an untracked file
                if file_exists:
                    # Untracked file - need to remove it
                    try:
                        if full_path.is_dir() and not full_path.is_symlink():
                            shutil.rmtree(full_path)
                        else:
                            full_path.unlink()
                        discarded.append(path)
                    except Exception as e:
                        errors.append({"path": path, "error": str(e)})
                else:
                    # File doesn't exist and restore failed - try legacy checkout
                    success2, _, stderr2 = run_git_command(
                        project_path, ["checkout", "HEAD", "--", path]
                    )
                    if success2:
                        discarded.append(path)
                    else:
                        errors.append(
                            {
                                "path": path,
                                "error": stderr.strip()
                                or stderr2.strip()
                                or "Cannot restore file",
                            }
                        )

        return JsonResponse(
            {
                "success": len(errors) == 0,
                "discarded": discarded,
                "errors": errors,
                "message": (
                    f"Discarded changes to {len(discarded)} file(s)"
                    if discarded
                    else "No changes discarded"
                ),
            }
        )

    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": "Invalid JSON"}, status=400)
    except Exception as e:
        logger.error(f"Error discarding changes: {e}", exc_info=True)
        return JsonResponse({"success": False, "error": str(e)}, status=500)


@require_http_methods(["POST"])
def api_git_commit(request, username, slug):
    """Commit staged changes."""
    try:
        user = get_object_or_404(User, username=username)
        project = get_object_or_404(Project, slug=slug, owner=user)

        if not check_project_write_access(request, project):
            return JsonResponse(
                {"success": False, "error": "Permission denied"}, status=403
            )

        data = json.loads(request.body)
        message = data.get("message", "").strip()
        push = data.get("push", False)

        if not message:
            return JsonResponse(
                {"success": False, "error": "Commit message is required"}, status=400
            )

        project_path = get_project_path(project)
        if not project_path or not project_path.exists():
            return JsonResponse(
                {"success": False, "error": "Project directory not found"}, status=404
            )

        # Check if there are staged changes
        success, stdout, stderr = run_git_command(
            project_path, ["diff", "--cached", "--name-only"]
        )
        if not stdout.strip():
            return JsonResponse(
                {
                    "success": False,
                    "error": "No staged changes to commit. Stage files first.",
                },
                status=400,
            )

        checked = keys_in_changes.check_commit(project_path)

        # Commit as the signed-in user (author AND committer), never as the
        # server: a host with no global identity otherwise fails the commit.
        success, stdout, stderr = run_git_command(
            project_path,
            ["commit", "-m", message],
            extra_env=git_identity_env(request.user),
        )
        if not success:
            return JsonResponse(
                {
                    "success": False,
                    "error": f"Commit failed: {stderr.strip()}",
                },
                status=500,
            )

        # Get commit hash
        hash_success, hash_out, _ = run_git_command(project_path, ["rev-parse", "HEAD"])
        commit_hash = hash_out.strip()[:8] if hash_success else "unknown"

        result = {
            "success": True,
            "message": f"Committed: {message}",
            "commit_hash": commit_hash,
            "pushed": False,
        }

        # Push if requested
        if push:
            options = keys_in_changes.checked_options(project_path, checked)
            push_success, push_out, push_err = run_git_command(
                project_path, ["push", *options, "origin", "HEAD"], timeout=60
            )
            if push_success:
                result["pushed"] = True
                result["message"] += " (pushed)"
            else:
                result["push_error"] = push_err.strip()

        return JsonResponse(result)

    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": "Invalid JSON"}, status=400)
    except keys_in_changes.KeysInChange as stopped:
        return stopped.as_json()
    except Exception as e:
        logger.error(f"Error committing: {e}", exc_info=True)
        return JsonResponse({"success": False, "error": str(e)}, status=500)


# EOF
