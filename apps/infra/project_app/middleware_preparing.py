"""App pages of a project that is still being created show "Preparing…".

The project row is visible from the first save of its creation, minutes before
its workspace, starter run and claims exist (services.project_readiness). An
app page opened in that window -- ``/apps/<app>/?project=<owner>/<slug>``, or
``/apps/<app>/`` on the last visited project -- would render a half-made
project: Writer answered raw JSON, or an abstract without its values.

This middleware answers such a page navigation with a short page that asks in
the background until the creation has finished, then the app opens as usual. It
applies to browser page loads only (``Accept: text/html``); API calls, static
files and every non-app path pass straight through.
"""

from __future__ import annotations

import re

from asgiref.sync import iscoroutinefunction, markcoroutinefunction, sync_to_async
from django.http import HttpResponse
from django.template.response import TemplateResponse

#: ``/apps/<app>/...`` -- every mounted app, never its API or static files.
_APP_PAGE = re.compile(r"^/apps/(?P<app>[a-z][a-z0-9-]*)/")
_NOT_A_PAGE = re.compile(r"/(api|static|media)(/|$)|\.[a-z0-9]{1,5}$")
#: Seconds between two questions of the preparing page.
RELOAD_AFTER_SECONDS = 3
#: Sent by the waiting page (preparing-wait.ts). It wants to know only whether
#: the setup has ended; making the app's page for that took up to half a minute,
#: and the page was then loaded, and made, a second time.
ASKS_HEADER = "X-Project-Preparing"


def is_app_page(path: str) -> bool:
    """Whether ``path`` is a page of an app, not its API or one of its files."""
    match = _APP_PAGE.match(path)
    if match is None or match.group("app") == "workspace":
        return False
    return not _NOT_A_PAGE.search(path[match.end() - 1 :])


def _is_page_navigation(request) -> bool:
    if request.method not in ("GET", "HEAD") or not is_app_page(request.path_info):
        return False
    return "text/html" in request.headers.get("Accept", "")


def preparing_project_for(request):
    """The project this app page would open, when it is still being created."""
    from .services.project_readiness import is_preparing
    from .services.project_scope import (
        PROJECT_QUERY_PARAM,
        find_accessible_project,
        last_visited_project,
    )

    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated or not _is_page_navigation(request):
        return None
    explicit = request.GET.get(PROJECT_QUERY_PARAM)
    project = (
        find_accessible_project(user, explicit)
        if explicit
        else last_visited_project(user)
    )
    return project if is_preparing(project) else None


def _only_asks(request) -> bool:
    return ASKS_HEADER in request.headers and _is_page_navigation(request)


def preparing_response(request, project):
    response = TemplateResponse(
        request,
        "project_app/projects/preparing.html",
        {"project": project, "reload_after_seconds": RELOAD_AFTER_SECONDS},
    )
    response["Cache-Control"] = "no-store"
    response["Retry-After"] = str(RELOAD_AFTER_SECONDS)
    response.render()
    return response


class ProjectPreparingMiddleware:
    """Hold app pages of a project being created behind a page that waits."""

    sync_capable = True
    async_capable = True

    def __init__(self, get_response):
        self.get_response = get_response
        if iscoroutinefunction(get_response):
            markcoroutinefunction(self)

    def __call__(self, request):
        if iscoroutinefunction(self.get_response):
            return self._acall(request)
        project = preparing_project_for(request)
        if project is not None:
            return preparing_response(request, project)
        if _only_asks(request):
            return HttpResponse(status=204)
        return self.get_response(request)

    async def _acall(self, request):
        project = await sync_to_async(preparing_project_for, thread_sensitive=True)(
            request
        )
        if project is not None:
            return await sync_to_async(preparing_response, thread_sensitive=True)(
                request, project
            )
        if _only_asks(request):
            return HttpResponse(status=204)
        return await self.get_response(request)
