"""``/new/bring/``: somebody with a paper of their own wants it on the Hub.

Every link to "bring your paper" comes here, so where it leads is decided in one
place: :func:`bring_paper_url`. With a project it goes to that project; without
one, a project is made first, and the creation page comes back here.
"""

from __future__ import annotations

from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from django.urls import reverse

from ...services.project_scope import PROJECT_QUERY_PARAM, find_accessible_project
from ...services.return_to_app import NEXT_PARAM


#: In the query of the "Add files" page: it says what becomes a paper.
PAPER_PARAM = "paper"


def bring_paper_url(project) -> str:
    """Where a paper is put into *project*: its "Add files" page."""
    page = reverse(
        "project_app:upload_files",
        kwargs={"username": project.owner.username, "slug": project.slug},
    )
    return f"{page}?{PAPER_PARAM}=1"


def brings_paper(path: str) -> bool:
    """Whether *path* (a ``next`` of the creation page) is this view."""
    return path.split("?")[0] == reverse("bring_paper")


@login_required
def bring_paper(request):
    project = find_accessible_project(
        request.user, request.GET.get(PROJECT_QUERY_PARAM)
    )
    if project is not None and project.can_edit(request.user):
        return redirect(bring_paper_url(project))
    here = urlencode({NEXT_PARAM: reverse("bring_paper")})
    return redirect(f"{reverse('project_create')}?{here}")
