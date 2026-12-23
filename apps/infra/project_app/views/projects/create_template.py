#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Project Create from Template View

Create template structure for an existing empty project.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext, gettext_noop

from ...models import Project
from .create_helpers import report_creation_failure


@login_required
def project_create_from_template(request, username, slug):
    """Create template structure for an existing empty project"""
    user = get_object_or_404(User, username=username)
    project = get_object_or_404(Project, slug=slug, owner=user)

    # Only project owner can create template
    if project.owner != request.user:
        messages.error(
            request, gettext("Only project owner can create template structure.")
        )
        return redirect("project_app:detail", username=username, slug=slug)

    if request.method == "POST":
        # Create template structure
        from apps.infra.project_app.services.project_filesystem import (
            get_project_filesystem_manager,
        )

        manager = get_project_filesystem_manager(project.owner)

        try:
            success, path = manager.create_project_from_template(project)

            if success:
                messages.success(
                    request,
                    gettext('Template structure created successfully for "%(name)s"!')
                    % {"name": project.name},
                )
            else:
                messages.error(request, gettext("Failed to create template structure."))
        except Exception as e:
            report_creation_failure(
                request, gettext_noop("Failed to create the template structure."), e
            )

        return redirect("project_app:detail", username=username, slug=slug)

    # GET request - show confirmation page or redirect
    return redirect("project_app:detail", username=username, slug=slug)


# EOF
