#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Project Delete View

Handle project deletion. The working tree on disk is removed after the
deletion commits (signals/project_files.py).
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext

from ...models import Project

TEMPLATE = "project_app/projects/delete.html"


@login_required
def project_delete(request, username, slug):
    """Delete project"""
    user = get_object_or_404(User, username=username)
    project = get_object_or_404(Project, slug=slug, owner=user)

    # Only project owner can delete
    if project.owner != request.user:
        messages.error(
            request, gettext("You don't have permission to delete this project.")
        )
        return redirect("project_app:detail", username=username, slug=slug)

    if project.is_home:
        messages.error(request, gettext("The home project cannot be deleted."))
        return redirect("project_app:detail", username=username, slug=slug)

    if request.method == "POST":
        # Verify confirmation text matches "username/slug"
        confirmation = request.POST.get("confirmation", "").strip()
        expected_confirmation = f"{username}/{slug}"

        if confirmation != expected_confirmation:
            messages.error(
                request,
                gettext(
                    'Confirmation text does not match. Please type "%(text)s" exactly.'
                )
                % {"text": expected_confirmation},
            )
            return render(request, TEMPLATE, {"project": project})

        project_name = project.name
        project.delete()
        messages.success(
            request,
            gettext('Project "%(name)s" deleted successfully') % {"name": project_name},
        )
        return redirect("project_app:user_profile", username=request.user.username)

    return render(request, TEMPLATE, {"project": project})


# EOF
