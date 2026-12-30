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

from django.http import JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from ....services import guest_writing, keys_in_changes
from ....services.failed_answer import (
    PATH_NOT_ALLOWED,
    failed_json,
)
from ....services.filesystem.permissions import (
    in_vcs_metadata,
    is_vcs_metadata,
    names_vcs_metadata,
)
from ....services.git_words import git_failed
from .file_ops_utils import (
    err_json,
    err_no_path,
    first_error,
    get_project_context,
    validate_path,
)
from .git_utils import git_identity_env, run_git_command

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


def _is_new(project_path, restore_said: str) -> bool:
    """Whether Git itself does not know the file whose restore failed.

    Only then may discarding delete it. A busy lock, a damaged repository or a
    missing Git fail as well, and say nothing about the file.
    """
    if not (Path(project_path) / ".git").exists():
        return False  # nobody could know it
    if "did not match any file" in restore_said:
        return True
    if "could not resolve" not in restore_said:
        return False
    # No last commit to restore from: is there really none?
    asked, commits, _err = run_git_command(project_path, ["rev-list", "--all", "-n1"])
    return asked and not commits.strip()


@require_http_methods(["POST"])
def api_git_discard(request, username, slug):
    """Discard changes to files (revert to last commit)."""
    try:
        project, project_path, error = get_project_context(request, username, slug)
        if error:
            return error

        data = json.loads(request.body)
        paths = data.get("paths", [])

        if not paths:
            return err_no_path()

        # Discard changes for each file
        discarded = []
        errors = []
        for path in paths:
            if guest_writing.refuses(request.user, project_path, str(path)):
                errors.append({"path": path, "error": guest_writing.REFUSED})
                continue
            full_path = _entry_in_project(project_path, path)
            if full_path is None:
                errors.append({"path": path, "error": PATH_NOT_ALLOWED})
                continue
            file_exists = full_path.exists() or full_path.is_symlink()

            # Try to restore from HEAD
            success, stdout, stderr = run_git_command(
                project_path,
                ["--literal-pathspecs", "restore", "--source=HEAD", "--", path],
            )

            if success:
                discarded.append(path)
            else:
                if file_exists and _is_new(project_path, stderr):
                    # Untracked file - need to remove it
                    try:
                        if full_path.is_dir() and not full_path.is_symlink():
                            shutil.rmtree(full_path)
                        else:
                            full_path.unlink()
                        discarded.append(path)
                    except OSError as e:
                        words = git_failed(str(e), project, what="discard")
                        errors.append({"path": path, "error": words})
                else:
                    # Restore failed otherwise - try legacy checkout, which
                    # changes nothing either when it fails
                    success2, _, stderr2 = run_git_command(
                        project_path,
                        ["--literal-pathspecs", "checkout", "HEAD", "--", path],
                    )
                    if success2:
                        discarded.append(path)
                    else:
                        errors.append(
                            {
                                "path": path,
                                "error": git_failed(
                                    f"{stderr}\n{stderr2}", project, what="restore"
                                ),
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
                **first_error(errors),
            }
        )

    except json.JSONDecodeError:
        return err_json()
    except Exception:
        logger.exception("Error discarding changes")
        return failed_json()


@require_http_methods(["POST"])
def api_git_commit(request, username, slug):
    """Commit staged changes."""
    try:
        project, project_path, error = get_project_context(request, username, slug)
        if error:
            return error

        data = json.loads(request.body)
        message = data.get("message", "").strip()
        push = data.get("push", False)

        if not message:
            return JsonResponse(
                {"success": False, "error": _("Write a commit message first.")},
                status=400,
            )

        # Check if there are staged changes
        success, stdout, stderr = run_git_command(
            project_path, ["diff", "--cached", "--name-only"]
        )
        if not stdout.strip():
            return JsonResponse(
                {
                    "success": False,
                    "error": _(
                        "No changes are staged. Stage the files to commit first."
                    ),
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
                    "error": git_failed(f"{stderr}\n{stdout}", project, what="commit"),
                },
                status=500,
            )

        # Get commit hash
        hash_success, hash_out, _err = run_git_command(
            project_path, ["rev-parse", "HEAD"]
        )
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
                result["push_error"] = git_failed(push_err, project, what="push")

        return JsonResponse(result)

    except json.JSONDecodeError:
        return err_json()
    except keys_in_changes.KeysInChange as stopped:
        return stopped.as_json()
    except Exception:
        logger.exception("Error committing")
        return failed_json()


# EOF
