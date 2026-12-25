"""``/<owner>/<slug>/settings/keys/``: the keys found, and the owner's answers."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from ..models import Project
from ..services import key_findings

#: One page shows this many places; answered ones make room for the rest.
_SHOWN = 500


@login_required
@require_http_methods(["GET", "POST"])
def project_keys(request, username, slug):
    project = get_object_or_404(Project, slug=slug, owner__username=username)
    if not key_findings.may_answer(request.user, project):
        raise Http404
    if request.method == "POST":
        count = key_findings.not_real(
            project, request.user, request.POST.getlist("finding")
        )
        if count:
            messages.success(
                request,
                _("Noted: not a real key. Now you can push, save or publish again."),
            )
        else:
            messages.error(request, _("Choose at least one place."))
        return redirect("project_app:keys", username=username, slug=slug)
    return render(
        request,
        "project_app/projects/keys.html",
        {
            "project": project,
            "findings": key_findings.open_findings(project)[:_SHOWN],
        },
    )
