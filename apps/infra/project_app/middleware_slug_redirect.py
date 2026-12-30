"""An old project URL still finds the renamed project.

When a project is renamed (``services.project_rename``) its old slug is kept
in :class:`ProjectSlugHistory`. A request for ``/<owner>/<old-slug>/<rest>``
that would answer 404 is redirected to ``/<owner>/<new-slug>/<rest>`` (query
string kept), but only:

* when no live project has that slug now (a live project always wins), and
* for someone who may see the project: a private project's new name is not
  told to a stranger who knows the old one (they keep the 404).

Only 404 answers are looked at, so every other request costs nothing.
"""

from __future__ import annotations

import re

from asgiref.sync import iscoroutinefunction, markcoroutinefunction, sync_to_async
from django.http import HttpResponseRedirect

_PROJECT_PATH = re.compile(r"^/(?P<owner>[^/]+)/(?P<slug>[^/]+)(?P<rest>/.*)?$")


def renamed_location(request) -> str | None:
    """The renamed project's URL for this request's path, or None."""
    match = _PROJECT_PATH.match(request.path_info)
    if match is None:
        return None
    from config.urls_helpers import RESERVED_PATHS

    # A reserved first segment (/api/, /static/, /apps/, ...) is a route, never
    # a username: its 404s are not old project URLs and must not touch the DB.
    if match["owner"] in RESERVED_PATHS:
        return None
    from .models import Project, ProjectSlugHistory
    from .utils.project_lookup import project_at

    if project_at(Project.objects.all(), match["owner"], match["slug"]) is not None:
        return None
    history = ProjectSlugHistory.objects.select_related("project__owner").filter(
        old_slug=match["slug"]
    )
    row = (
        history.filter(owner__username=match["owner"]).first()
        or history.filter(project__org_owner__slug=match["owner"]).first()
    )
    if row is None or not row.project.can_view(getattr(request, "user", None)):
        return None
    project = row.project
    location = f"/{project.owner.username}/{project.slug}{match['rest'] or '/'}"
    query = request.META.get("QUERY_STRING", "")
    return f"{location}?{query}" if query else location


def _redirect_or(request, response):
    if response.status_code != 404 or request.method not in ("GET", "HEAD"):
        return response
    location = renamed_location(request)
    return HttpResponseRedirect(location) if location else response


class ProjectSlugRedirectMiddleware:
    """Send a 404 under a project's old slug to its current URL."""

    sync_capable = True
    async_capable = True

    def __init__(self, get_response):
        self.get_response = get_response
        if iscoroutinefunction(get_response):
            markcoroutinefunction(self)

    def __call__(self, request):
        if iscoroutinefunction(self.get_response):
            return self._acall(request)
        return _redirect_or(request, self.get_response(request))

    async def _acall(self, request):
        response = await self.get_response(request)
        if response.status_code != 404:
            return response
        return await sync_to_async(_redirect_or, thread_sensitive=True)(
            request, response
        )
