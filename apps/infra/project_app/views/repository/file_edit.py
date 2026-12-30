#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2025-11-04"
# File: /home/ywatanabe/proj/scitex-hub/apps/project_app/views/repository/file_edit.py
# ----------------------------------------
"""
Repository File Edit

Handles file editing functionality.
"""

from __future__ import annotations

import logging

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.contrib.auth.models import User
from django.utils.translation import gettext as _

from apps.infra.project_app.services.failed_answer import told
from apps.infra.project_app.models import Project
from apps.infra.project_app.services.filesystem.permissions import (
    validate_path_in_project,
)

from apps.infra.project_app.services.editable_text import (
    NotEditable,
    read_editable,
    save_edited,
)

logger = logging.getLogger(__name__)


@login_required
def project_file_edit(request, username, slug, file_path):
    """
    Edit file content.

    This view is separated from file_view to keep files under 200 lines.
    """
    user = get_object_or_404(User, username=username)
    project = get_object_or_404(Project, slug=slug, owner=user)

    # Only project owner can edit files
    if not (project.owner == request.user):
        messages.error(request, _("Only project owner can edit files."))
        return redirect("project_app:detail", username=username, slug=slug)

    # Get file path
    from apps.infra.project_app.services.project_filesystem import (
        get_project_filesystem_manager,
    )

    manager = get_project_filesystem_manager(project.owner)
    project_path = manager.get_project_root_path(project)

    if not project_path or not project_path.exists():
        messages.error(request, _("Project directory not found."))
        return redirect("project_app:detail", username=username, slug=slug)

    full_file_path = project_path / file_path

    # Security check: component-wise containment (UNROUTED shadowed duplicate).
    try:
        full_file_path = full_file_path.resolve()
        if not validate_path_in_project(project_path, full_file_path):
            messages.error(request, _("Invalid file path."))
            return redirect("project_app:detail", username=username, slug=slug)
    except (OSError, RuntimeError):
        messages.error(request, _("Invalid file path."))
        return redirect("project_app:detail", username=username, slug=slug)

    # Check if file exists and is a file
    if not full_file_path.exists() or not full_file_path.is_file():
        messages.error(request, _("File not found."))
        return redirect("project_app:detail", username=username, slug=slug)

    if request.method == "POST":
        # Save edited content
        new_content = request.POST.get("content", "")
        try:
            save_edited(full_file_path, new_content)
            messages.success(
                request,
                _("File '%(name)s' saved successfully!")
                % {"name": full_file_path.name},
            )
            return redirect(
                "project_app:file_view",
                username=username,
                slug=slug,
                file_path=file_path,
            )
        except Exception as e:
            logger.exception("project_file_edit failed")
            messages.error(request, told(e))

    # Read current content for editing
    try:
        file_content = read_editable(full_file_path)
    except NotEditable as e:
        messages.error(request, str(e))
        return redirect(
            "project_app:file_view", username=username, slug=slug, file_path=file_path
        )
    except Exception as e:
        logger.exception("project_file_edit failed")
        messages.error(request, told(e))
        return redirect("project_app:detail", username=username, slug=slug)

    # Build breadcrumb
    breadcrumbs = [{"name": project.name, "url": f"/{username}/{slug}/"}]
    path_parts = file_path.split("/")
    current_path = ""
    for i, part in enumerate(path_parts):
        current_path += part
        if i < len(path_parts) - 1:
            current_path += "/"
            breadcrumbs.append(
                {"name": part, "url": f"/{username}/{slug}/{current_path}"}
            )
        else:
            breadcrumbs.append({"name": part, "url": None})

    context = {
        "project": project,
        "file_name": full_file_path.name,
        "file_path": file_path,
        "file_content": file_content,
        "breadcrumbs": breadcrumbs,
        "mode": "edit",
    }
    return render(request, "project_app/repository/file_edit.html", context)


# EOF
