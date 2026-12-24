"""``/<owner>/<slug>/archive.zip``: the project page's "Download ZIP".

For everybody who may see the project, signed in or not: a public project's
files are open one by one, so they are open together. It streams the same zip as
the API's ``hub.projects.export`` (``services.project_archive``), which leaves
out what is not for this reader. Absent and not-yours answer the same: 404 for
somebody signed in, else the sign-in page.

A browser gets a page with one plain sentence where there is no zip to give, and
is told the size of a large one before it starts; anything else (curl) gets the
sentence as text, and a large zip at once.
"""

from __future__ import annotations

from django.contrib.auth.views import redirect_to_login
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.template.defaultfilters import filesizeformat
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from apps.infra.project_app.services import project_archive
from apps.infra.project_app.utils.project_lookup import get_project_by_owner_slug
from apps.workspace.scholar_app.middleware.rate_limit import (
    rate_limit,
    refused_to_a_visitor,
)

#: From this size on, a browser is told the size before the download starts.
LARGE_BYTES = 100 * 1024**2
#: The query that says "yes, start".
CONFIRMED = "start"


def _is_browser(request) -> bool:
    return "text/html" in request.headers.get("Accept", "")


def _say(request, project, sentence: str, *, status: int, start: str = ""):
    """*sentence* as a page, with a button to *start* where there is one."""
    if not _is_browser(request):
        return HttpResponse(
            f"{sentence}\n", status=status, content_type="text/plain; charset=utf-8"
        )
    return render(
        request,
        "project_app/projects/archive.html",
        {"project": project, "sentence": sentence, "start": start},
        status=status,
    )


@require_http_methods(["GET"])
@rate_limit("project_archive", refused=refused_to_a_visitor)
def project_archive_zip(request, username, slug):
    """Stream the project's files as ``<slug>.zip``."""
    try:
        project = get_project_by_owner_slug(username, slug)
        if not project.can_view(request.user):
            raise Http404("project not found")
    except Http404:
        if request.user.is_authenticated:
            raise
        return redirect_to_login(request.get_full_path())

    root = project_archive.project_root(project)
    files, left_out = [], []
    if root is not None:
        files, left_out = project_archive.for_user(
            project, project_archive.members(root), request.user
        )
    if not files:
        return _say(
            request,
            project,
            _("This project has no files on the Hub to download."),
            status=404,
        )

    total = project_archive.total_bytes(files)
    limit = project_archive.limit_bytes(request.user)
    size = {"count": len(files), "size": filesizeformat(total)}
    if total > limit:
        return _say(
            request,
            project,
            _(
                "This project holds %(count)s files, %(size)s in all. One download "
                "may hold at most %(limit)s, so please download the files you need "
                "one by one."
            )
            % {**size, "limit": filesizeformat(limit)},
            status=413,
        )
    if total > LARGE_BYTES and _is_browser(request) and CONFIRMED not in request.GET:
        return _say(
            request,
            project,
            _("This project holds %(count)s files, %(size)s in all.") % size,
            status=200,
            start=f"{request.path}?{CONFIRMED}=1",
        )
    return project_archive.response(project, files, left_out)
