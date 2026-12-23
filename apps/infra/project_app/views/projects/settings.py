#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Project Settings View

Handle project settings management.
"""

from django.core.exceptions import ValidationError
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib import messages
from django.utils.translation import gettext

from ...models import Project


@login_required
def project_settings(request, username, slug):
    """
    Project settings page

    URL: /<username>/<slug>/settings/
    """
    user = get_object_or_404(User, username=username)
    project = get_object_or_404(Project, slug=slug, owner=user)

    # Only project owner can access settings
    if project.owner != request.user:
        messages.error(request, gettext("You don't have permission to access project settings."))
        return redirect("project_app:detail", username=username, slug=slug)

    if request.method == "POST":
        # Handle settings updates
        visibility = request.POST.get("visibility")
        if visibility in ["public", "private", "internal"]:
            project.visibility = visibility
            try:
                project.save()
            except ValidationError as refused:
                messages.error(request, " ".join(refused.messages))
            else:
                messages.success(request, gettext("Project settings updated successfully"))
            return redirect("project_app:settings", username=username, slug=slug)

    context = {"project": project}
    return render(request, "project_app/projects/settings.html", context)


# EOF
