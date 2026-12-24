#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2025-11-28"
# File: /home/ywatanabe/proj/scitex-hub/apps/project_app/views/directory_views/browse.py
# ----------------------------------------
"""
Directory Browsing Views Module

This module contains views for browsing project directories and files:
- project_directory_dynamic: Dynamic directory browser for any path
- project_directory: Browse scientific workflow directories
"""

from __future__ import annotations

import logging
import subprocess

from django.contrib import messages
from django.contrib.auth.models import User
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _

from ...models import Project
from ...services.filesystem.permissions import (
    in_vcs_metadata,
    is_vcs_metadata,
    validate_path_in_project,
)
from ...services.hidden_files import closed_to, hides_from
from ...services.last_changes import last_changes
from ..repository.api.permissions import check_project_read_access

logger = logging.getLogger(__name__)


def project_directory_dynamic(request, username, slug, directory_path):
    """
    Dynamic directory browser - handles ANY directory path.

    URLs like:
    - /username/project/scripts/
    - /username/project/scripts/mnist/
    - /username/project/paper/manuscript/
    - /username/project/data/raw/images/
    """
    from ...services.filesystem.permissions import canonical_repository_relative_path

    if canonical_repository_relative_path(directory_path) is None:
        raise Http404
    user = get_object_or_404(User, username=username)
    project = get_object_or_404(Project, slug=slug, owner=user)

    # Check access permissions (includes visitor session check)
    has_access = check_project_read_access(request, project)

    if not has_access:
        if not request.user.is_authenticated:
            from django.contrib.auth.views import redirect_to_login

            return redirect_to_login(request.get_full_path())
        else:
            messages.error(
                request, _("You don't have permission to access this project.")
            )
            return redirect("project_app:detail", username=username, slug=slug)

    # Get project path
    from apps.infra.project_app.services.project_filesystem import (
        get_project_filesystem_manager,
    )

    manager = get_project_filesystem_manager(project.owner)
    project_path = manager.get_project_root_path(project)

    if not project_path or not project_path.exists():
        messages.error(request, _("Project directory not found."))
        return redirect("project_app:detail", username=username, slug=slug)

    # The same answer as the file viewer's, also behind a link in the project.
    if in_vcs_metadata(project_path, directory_path):
        raise Http404

    # A hidden folder and the names in it are for the members only.
    if closed_to(request.user, project, directory_path):
        raise Http404
    hides = hides_from(request.user, project)

    # Construct full directory path
    full_directory_path = project_path / directory_path

    # Security check: component-wise containment, not a string prefix match.
    # CONTAINMENT ONLY -- read access above permits visibility == "public", so
    # a tenant-ownership check would break anonymous public repo browsing.
    try:
        full_directory_path = full_directory_path.resolve()
        if not validate_path_in_project(project_path, full_directory_path):
            logger.warning("Rejected out-of-project directory: %s", full_directory_path)
            messages.error(request, _("Invalid directory path."))
            return redirect("project_app:detail", username=username, slug=slug)
    except (OSError, RuntimeError):
        logger.warning(
            "Failed to resolve directory: %s", full_directory_path, exc_info=True
        )
        messages.error(request, _("Invalid directory path."))
        return redirect("project_app:detail", username=username, slug=slug)

    # Check if directory exists
    if not full_directory_path.exists():
        # A 404, like a missing file: a guessed path answers the same whether
        # it never existed or was never published.
        raise Http404("Directory not found")

    # Get directory contents
    contents = []
    try:
        for item in full_directory_path.iterdir():
            if is_vcs_metadata(item) or (hides and item.name.startswith(".")):
                continue
            # Show all files and directories including hidden files
            # Skip only special directories like .git
            if item.is_dir() and item.name in [
                ".git",
                "__pycache__",
                "node_modules",
                ".venv",
                "venv",
            ]:
                continue

            # Check if it's a symlink
            is_symlink = item.is_symlink()
            symlink_target = None
            if is_symlink:
                try:
                    target = item.readlink()
                    symlink_target = str(target)
                except (OSError, ValueError):
                    symlink_target = None

            if item.is_file():
                contents.append(
                    {
                        "name": item.name,
                        "type": "file",
                        "size": item.stat().st_size,
                        "modified": item.stat().st_mtime,
                        "path": str(item.relative_to(project_path)),
                        "is_symlink": is_symlink,
                        "symlink_target": symlink_target,
                    }
                )
            elif item.is_dir():
                contents.append(
                    {
                        "name": item.name,
                        "type": "directory",
                        "path": str(item.relative_to(project_path)),
                        "is_symlink": is_symlink,
                        "symlink_target": symlink_target,
                    }
                )
    except PermissionError:
        messages.error(request, _("Permission denied accessing directory."))
        return redirect("project_app:detail", username=username, slug=slug)

    # Sort: directories first, then files, alphabetically
    contents.sort(key=lambda x: (x["type"] == "file", x["name"].lower()))

    changes = last_changes(
        project_path, [item["name"] for item in contents], directory_path
    )
    for item in contents:
        item.update(changes.get(item["name"], {}))

    # Separate directories and files for template
    directories = [item for item in contents if item["type"] == "directory"]
    files = [item for item in contents if item["type"] == "file"]

    # Build breadcrumb navigation
    breadcrumbs = [
        {"name": project.name, "url": f"/{username}/{slug}/", "is_last": False}
    ]

    # Add each path component to breadcrumbs
    path_parts = [p for p in directory_path.split("/") if p]  # Filter empty strings
    current_path = ""
    for idx, part in enumerate(path_parts):
        current_path += part + "/"
        is_last = idx == len(path_parts) - 1  # Last item in the path
        breadcrumbs.append(
            {
                "name": part,
                "url": f"/{username}/{slug}/{current_path}",
                "is_last": is_last,
            }
        )

    context = {
        "project": project,
        "directory": path_parts[0] if path_parts else directory_path,
        "subpath": "/".join(path_parts[1:]) if len(path_parts) > 1 else None,
        "breadcrumb_path": directory_path,
        "contents": contents,  # Keep for backwards compatibility
        "directories": directories,  # Template expects this
        "files": files,  # Template expects this
        "breadcrumbs": breadcrumbs,
        "can_edit": project.owner == request.user
        or project.has_member(request.user),
    }

    return render(request, "project_app/repository/directory_browser.html", context)


def project_directory(request, username, slug, directory, subpath=None):
    """
    Browse scientific workflow directories within a project.

    URLs like:
    - /username/project-name/scripts/
    - /username/project-name/scripts/analysis/
    - /username/project-name/data/raw/
    """
    user = get_object_or_404(User, username=username)
    project = get_object_or_404(Project, slug=slug, owner=user)

    # Check access permissions (includes visitor session check)
    has_access = check_project_read_access(request, project)

    if not has_access:
        if not request.user.is_authenticated:
            from django.contrib.auth.views import redirect_to_login

            return redirect_to_login(request.get_full_path())
        else:
            messages.error(
                request, _("You don't have permission to access this project.")
            )
            return redirect("project_app:detail", username=username, slug=slug)

    # Get the project directory manager
    from apps.infra.project_app.services.project_filesystem import (
        get_project_filesystem_manager,
    )

    manager = get_project_filesystem_manager(project.owner)
    project_path = manager.get_project_root_path(project)

    if not project_path or not project_path.exists():
        messages.error(request, _("Project directory not found."))
        return redirect("project_app:detail", username=username, slug=slug)

    # Construct the full directory path
    if subpath:
        directory_path = project_path / directory / subpath
        breadcrumb_path = f"{directory}/{subpath}"
    else:
        directory_path = project_path / directory
        breadcrumb_path = directory

    # Security check: component-wise containment, not a string prefix match.
    # CONTAINMENT ONLY -- see the note on project_directory_dynamic above.
    try:
        directory_path = directory_path.resolve()
        if not validate_path_in_project(project_path, directory_path):
            logger.warning("Rejected out-of-project directory: %s", directory_path)
            messages.error(request, _("Invalid directory path."))
            return redirect("project_app:detail", username=username, slug=slug)
    except (OSError, RuntimeError):
        logger.warning("Failed to resolve directory: %s", directory_path, exc_info=True)
        messages.error(request, _("Invalid directory path."))
        return redirect("project_app:detail", username=username, slug=slug)

    # Check if directory exists
    if not directory_path.exists():
        messages.error(
            request, _("Directory '%(path)s' not found.") % {"path": breadcrumb_path}
        )
        return redirect("project_app:detail", username=username, slug=slug)

    # Get directory contents
    contents = []
    try:
        # Helper function to get git commit info for a file/folder
        def get_git_info(path):
            """Get last commit message, author, hash, and time for a file/folder"""
            try:
                # Get last commit for this file (including hash)
                result = subprocess.run(
                    [
                        "git",
                        "log",
                        "-1",
                        "--format=%an|%ar|%s|%h",
                        "--",
                        str(path.name),
                    ],
                    cwd=project_path,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )

                if result.returncode == 0 and result.stdout.strip():
                    author, time_ago, message, commit_hash = (
                        result.stdout.strip().split("|", 3)
                    )
                    return {
                        "author": author,
                        "time_ago": time_ago,
                        "message": message[:80],  # Truncate to 80 chars
                        "hash": commit_hash,
                    }
            except Exception as e:
                logger.debug(f"Error getting git info for {path}: {e}")

            return {"author": "", "time_ago": "", "message": "", "hash": ""}

        for item in directory_path.iterdir():
            if is_vcs_metadata(item):
                continue
            # Show all files and directories including dotfiles
            git_info = get_git_info(item)

            if item.is_file():
                contents.append(
                    {
                        "name": item.name,
                        "type": "file",
                        "size": item.stat().st_size,
                        "modified": item.stat().st_mtime,
                        "path": str(item.relative_to(project_path)),
                        "author": git_info.get("author", ""),
                        "time_ago": git_info.get("time_ago", ""),
                        "message": git_info.get("message", ""),
                        "hash": git_info.get("hash", ""),
                    }
                )
            elif item.is_dir():
                contents.append(
                    {
                        "name": item.name,
                        "type": "directory",
                        "path": str(item.relative_to(project_path)),
                        "author": git_info.get("author", ""),
                        "time_ago": git_info.get("time_ago", ""),
                        "message": git_info.get("message", ""),
                        "hash": git_info.get("hash", ""),
                    }
                )
    except PermissionError:
        messages.error(request, _("Permission denied accessing directory."))
        return redirect("project_app:detail", username=username, slug=slug)

    # Sort contents: directories first, then files, both alphabetically
    contents.sort(key=lambda x: (x["type"] == "file", x["name"].lower()))

    # Build breadcrumb navigation
    breadcrumbs = [
        {"name": project.name, "url": project.get_absolute_url()},
        {
            "name": directory,
            "url": f"{project.get_absolute_url()}{directory}/",
        },
    ]

    if subpath:
        path_parts = subpath.split("/")
        current_path = directory
        for part in path_parts:
            current_path += f"/{part}"
            breadcrumbs.append(
                {
                    "name": part,
                    "url": f"{project.get_absolute_url()}{current_path}/",
                }
            )

    context = {
        "project": project,
        "directory": directory,
        "subpath": subpath,
        "breadcrumb_path": breadcrumb_path,
        "contents": contents,
        "breadcrumbs": breadcrumbs,
        "can_edit": project.owner == request.user
        or project.has_member(request.user),
    }

    return render(request, "project_app/repository/directory_browser.html", context)


# EOF
