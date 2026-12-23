#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Directory Views - File View Module

Multi-mode file viewer with support for:
- View mode with syntax highlighting
- Edit mode for text files
- Raw/download mode for binary files
- Blame mode showing git authorship per line
- Markdown rendering
- Binary file detection and handling

Re-exports handlers from specialized submodules:
- file_view_utils: Common utility functions
- file_view_modes: Mode-specific handlers
"""

from __future__ import annotations

import logging

from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext

from apps.infra.project_app.services.failed_answer import told

from ...models import Project
from ...services.file_findings import KEPT_MESSAGE, finding_in
from ...services.filesystem.permissions import is_project_member
from ...services.syntax_highlighting import detect_language
from ..repository.api.permissions import check_project_read_access
from .file_view_modes import handle_blame_mode, handle_edit_mode, handle_raw_mode
from .file_view_utils import build_breadcrumbs, get_file_context, get_git_info

logger = logging.getLogger(__name__)


def project_file_view(request, username, slug, file_path):
    """
    View/Edit file contents (GitHub-style /blob/).

    Modes (via query parameter):
    - ?mode=view (default) - View with syntax highlighting
    - ?mode=edit - Edit file content
    - ?mode=raw - Serve raw file content
    - ?mode=blame - Show git blame information
    """
    from django.contrib.auth.models import User

    mode = request.GET.get("mode", "view")
    user = get_object_or_404(User, username=username)
    project = get_object_or_404(Project, slug=slug, owner=user)

    from ...services.filesystem.permissions import canonical_repository_relative_path

    if canonical_repository_relative_path(file_path) is None:
        raise Http404

    # Check access
    if not check_project_read_access(request, project):
        # The same 404 as a missing project or file, in every mode: a file
        # page of a project this visitor may not read reveals nothing, not
        # even that the project exists (no redirect to the project page).
        raise Http404("File not found")

    # In a project that has files on disk, a path that is not one of them (or
    # that this visitor may not read) is a 404 in every mode: a guessed path
    # answers the same whether it never existed or was never published, never
    # "200 with an empty viewer". A project with no directory yet keeps the
    # empty tree for a plain link.
    result = get_file_context(request, username, slug, file_path)
    if result is None and _has_project_directory(project):
        raise Http404("File not found")

    # A plain /blob/<path> link opens the file-tree Project UI with the file
    # open in the viewer (operator 2026-09-14: one Project UI on every entry
    # point). Explicit modes (?mode=raw|download|edit|blame) and
    # ?view=repository keep the GitHub-style file screen below.
    if not request.GET.get("mode") and not request.GET.get("view"):
        from ..projects.detail import render_project_tree

        return render_project_tree(
            request,
            project,
            username,
            open_file=file_path,
            repository_view_url=f"/{username}/{slug}/blob/{file_path}?view=repository",
        )

    if result is None:
        if mode in ("raw", "download"):
            raise Http404
        messages.error(request, gettext("File not found or invalid path."))
        return redirect("project_app:detail", username=username, slug=slug)

    _, _, project_path, full_file_path = result

    # A file the virus scan found something in is for the members only.
    finding = finding_in(project, full_file_path)
    if finding is not None and not is_project_member(request.user, project):
        return HttpResponse(
            str(KEPT_MESSAGE), status=403, content_type="text/plain; charset=utf-8"
        )

    # Get Git info
    git_info = get_git_info(request, project, project_path, file_path)

    # File metadata
    file_name = full_file_path.name
    file_ext = full_file_path.suffix.lower()
    file_size = full_file_path.stat().st_size

    # Handle raw/download mode
    if mode in ("raw", "download"):
        return handle_raw_mode(full_file_path, file_name, file_ext, mode)

    # Handle blame mode
    if mode == "blame":
        return handle_blame_mode(
            request, username, slug, file_path, project, project_path, git_info
        )

    # Handle edit mode
    if mode == "edit":
        return handle_edit_mode(
            request, username, slug, file_path, project, full_file_path, file_name
        )

    # Handle view mode (default)
    return _handle_view_mode(
        request,
        username,
        slug,
        file_path,
        project,
        full_file_path,
        file_name,
        file_ext,
        file_size,
        git_info,
        finding,
    )


def _handle_view_mode(
    request,
    username,
    slug,
    file_path,
    project,
    full_file_path,
    file_name,
    file_ext,
    file_size,
    git_info,
    finding,
):
    """Handle view mode - display file with appropriate rendering."""
    MAX_DISPLAY_SIZE = 1024 * 1024  # 1MB

    try:
        if file_size > MAX_DISPLAY_SIZE:
            render_type = "binary"
            file_content = (
                f"File too large to display ({file_size:,} bytes). "
                f"Maximum size: {MAX_DISPLAY_SIZE:,} bytes."
            )
            file_html = None
            language = None
        else:
            render_type, file_content, file_html, language = _read_and_render_file(
                full_file_path, file_ext, file_name, file_size
            )

    except Exception as e:
        logger.exception("_handle_view_mode failed")
        messages.error(request, told(e))
        return redirect("project_app:detail", username=username, slug=slug)

    breadcrumbs = build_breadcrumbs(project, username, slug, file_path)

    context = {
        "project": project,
        "file_name": file_name,
        "file_path": file_path,
        "file_size": file_size,
        "file_ext": file_ext,
        "file_content": file_content,
        "file_html": file_html,
        "render_type": render_type,
        "language": language,
        "breadcrumbs": breadcrumbs,
        "can_edit": project.owner == request.user,
        "git_info": git_info,
        "file_findings": [finding] if finding else [],
    }

    return render(request, "project_app/repository/file_view.html", context)


def _read_and_render_file(full_file_path, file_ext, file_name, file_size):
    """Read file and determine appropriate rendering method."""
    binary_extensions = [
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".ico",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
    ]

    is_binary = file_ext in binary_extensions

    if is_binary:
        if file_ext in [".png", ".jpg", ".jpeg", ".gif"]:
            return "image", None, None, None
        elif file_ext == ".pdf":
            return "pdf", None, None, None
        else:
            return "binary", f"Binary file ({file_size:,} bytes)", None, None

    # Try to read as text file
    try:
        with open(full_file_path, "r", encoding="utf-8") as f:
            file_content = f.read()

        language = detect_language(file_ext, file_name)

        if file_ext == ".md":
            from apps.user_content import render_user_markdown

            file_html = render_user_markdown(
                file_content,
                extensions=["fenced_code", "tables", "nl2br", "codehilite"],
            )
            return "markdown", file_content, file_html, language

        if language:
            return "code", file_content, None, language

        return "text", file_content, None, None

    except UnicodeDecodeError:
        return "binary", f"Binary file ({file_size:,} bytes)", None, None


def _has_project_directory(project) -> bool:
    from apps.infra.project_app.services.project_filesystem import (
        get_project_filesystem_manager,
    )

    return (
        get_project_filesystem_manager(project.owner).get_project_root_path(project)
        is not None
    )


# EOF
