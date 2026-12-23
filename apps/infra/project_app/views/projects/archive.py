"""``/<owner>/<slug>/archive.zip``: the project page's "Download ZIP".

A session view for a logged-in viewer of the project, streaming the same zip
as the API's ``hub.projects.export`` (``services.project_archive``). It
replaces a link to the Gitea archive, which pointed at an internal host and
held only committed files. Absent and not-yours are the same 404.
"""

from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.views.decorators.http import require_http_methods

from apps.infra.project_app.services import project_archive
from apps.infra.project_app.utils.project_lookup import get_project_by_owner_slug


@login_required
@require_http_methods(["GET"])
def project_archive_zip(request, username, slug):
    """Stream the project's files as ``<slug>.zip``."""
    project = get_project_by_owner_slug(username, slug)
    if not project.can_view(request.user):
        raise Http404("project not found")
    root = project_archive.project_root(project)
    if root is None:
        raise Http404("this project has no files on the Hub")
    files, left_out = project_archive.for_user(
        project, project_archive.members(root), request.user
    )
    limit = project_archive.limit_bytes(request.user)
    if project_archive.total_bytes(files) > limit:
        return HttpResponse(
            f"This project is larger than the {limit} bytes a download may hold.",
            status=413,
            content_type="text/plain; charset=utf-8",
        )
    return project_archive.response(project, files, left_out)
