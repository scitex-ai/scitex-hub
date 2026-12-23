#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Workflow Delete View

Handle workflow deletion.
"""

from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import HttpResponseForbidden
from django.utils.translation import gettext as _
import logging

from apps.infra.project_app.models import Project

# TODO: Uncomment when workflow models are available
# from apps.infra.project_app.models import Workflow
from .utils import delete_workflow_from_filesystem

logger = logging.getLogger(__name__)


@login_required
def workflow_delete(request, username, slug, workflow_id):
    """
    Delete workflow

    URL: /<username>/<slug>/actions/workflows/<workflow_id>/delete/
    """
    project = get_object_or_404(Project, owner__username=username, slug=slug)
    workflow = get_object_or_404(Workflow, id=workflow_id, project=project)

    # Check permissions
    if not project.can_edit(request.user):
        return HttpResponseForbidden("You don't have permission to edit this project")

    if request.method == "POST":
        workflow_name = workflow.name
        workflow.delete()

        # Delete from filesystem
        delete_workflow_from_filesystem(project, workflow)

        messages.success(
            request,
            _("Workflow '%(name)s' deleted successfully") % {"name": workflow_name},
        )
        return redirect("project_app:actions_list", username=username, slug=slug)

    context = {
        "project": project,
        "workflow": workflow,
    }

    return render(request, "project_app/workflows/delete_confirm.html", context)


# EOF
