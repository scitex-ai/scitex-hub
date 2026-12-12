"""Copy a project to another account (or to yourself under a new name).

``GET/POST /<owner>/<slug>/copy/`` -- owner only; the form names the target
account and the new project name. ``GET /<owner>/<slug>/copy/<id>/`` -- the
progress of one copy, for the person who started it.

The work itself is ``services.project_copy``; see its docstring for the rules.
"""

from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from ...models import Project, ProjectCopy
from ...services import project_copy

FORM_TEMPLATE = "project_app/projects/copy.html"
STATUS_TEMPLATE = "project_app/projects/copy_status.html"


def _owned_project(request, username, slug) -> Project:
    """The project, if the signed-in user owns it; 404 otherwise.

    A 404 (not 403) for everyone else, so the page does not confirm that a
    private project exists.
    """
    owner = get_object_or_404(User, username=username)
    project = get_object_or_404(Project, slug=slug, owner=owner)
    if project.owner_id != request.user.pk:
        raise Http404
    return project


@login_required
@require_http_methods(["GET", "POST"])
def project_copy_view(request, username, slug):
    project = _owned_project(request, username, slug)
    target = request.POST.get("target", request.user.username).strip()
    default_name = (
        project.slug if target != request.user.username else f"{project.slug}-copy"
    )
    name = request.POST.get("name", default_name).strip()
    error = ""
    if request.method == "POST":
        try:
            record = project_copy.plan_copy(request.user, project, target, name)
        except project_copy.CopyRefused as refusal:
            error = str(refusal)
        else:
            project_copy.start_copy(record)
            return redirect(
                "project_app:copy_status",
                username=username,
                slug=slug,
                copy_id=record.pk,
            )
    return render(
        request,
        FORM_TEMPLATE,
        {"project": project, "target": target, "name": name, "error": error},
        status=400 if error else 200,
    )


@login_required
def project_copy_status(request, username, slug, copy_id):
    record = get_object_or_404(ProjectCopy, pk=copy_id, actor=request.user)
    if record.source_label != f"{username}/{slug}":
        raise Http404
    return render(request, STATUS_TEMPLATE, {"copy": record})
