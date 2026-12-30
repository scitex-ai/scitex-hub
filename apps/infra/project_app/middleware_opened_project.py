"""Opening a page of a project one works in makes it the current project.

A mailed link opened a file of project Y, the page showed Y, and the next page
(Home, Scholar, the chat) was about X, the project chosen before: only the
header's menu and a few apps stored a choice. This is the one place that does it
for every page: ``/<owner>/<name>/...`` and ``?project=`` of any app.

A choice is stored for a person who opens a page, and for nothing else:

* the browser asks for a page to show: no ``fetch``, no frame, no preview or
  prefetch, no download, no program with a key. A second open tab that asks the
  server every few seconds therefore never changes the project;
* the page is opened, not loaded again. A page that reloads itself (after an
  update of the site every open tab does) says nothing about where the person
  went;
* the person is a member. A public project one only visits is shown and leaves
  the current one as it is.

``project_utils.get_current_project`` tells what happened when a default was
stored just because a page was rendered. A default is still never stored here:
the address has to name the project.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from asgiref.sync import iscoroutinefunction, markcoroutinefunction

_API = re.compile(r"^/(api|apps/[^/]+/api)/")
_NOT_SHOWN = re.compile(r"/archive\.zip$")
_FILE_MODES = ("raw", "download")
#: After signing in, a form's answer leads to the page asked for first. Browsers
#: mark it like a page loaded again.
_SIGN_IN = ("/auth/", "/accounts/")


def _loaded_again(request) -> bool:
    asked = request.headers.get("Cache-Control", "").replace(" ", "").lower()
    if asked not in ("max-age=0", "no-cache"):
        return False
    return not urlsplit(request.headers.get("Referer", "")).path.startswith(_SIGN_IN)


def opens_a_page(request) -> bool:
    """Whether a person, signed in in a browser, opens a page to look at it."""
    from django.contrib.auth import SESSION_KEY

    from apps.infra.auth_app.mfa_policy import is_navigation
    from apps.infra.workspace_app.site_dock import is_embedded_request

    if request.method != "GET" or _API.match(request.path_info):
        return False
    if "text/html" not in request.headers.get("Accept", ""):
        return False
    if not is_navigation(request) or is_embedded_request(request):
        return False
    if request.headers.get("Sec-Purpose") or request.headers.get("Purpose"):
        return False
    if _NOT_SHOWN.search(request.path_info) or request.GET.get("mode") in _FILE_MODES:
        return False
    if _loaded_again(request):
        return False
    return SESSION_KEY in request.session


class OpenedProjectMiddleware:
    """Before the view, so that the page itself already names the project."""

    sync_capable = True
    async_capable = True

    def __init__(self, get_response):
        self.get_response = get_response
        if iscoroutinefunction(get_response):
            markcoroutinefunction(self)

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        if not request.user.is_authenticated or not opens_a_page(request):
            return None
        from apps.infra.workspace_app.context_processors import linked_project

        from .services.project_utils import set_current_project

        project = linked_project(request)
        if project is not None:
            set_current_project(request, project)
        return None
