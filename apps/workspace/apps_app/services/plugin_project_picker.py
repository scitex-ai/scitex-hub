#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""First a project, then the app: the one answer for every app that needs one.

Which apps need a project is their own manifest's fact
(``ModuleConfig.needs_project``); no app is named here. The mount guard
(``plugin_guards``) asks :func:`project_answer` once sign-in and audience are
settled, so a tile, the dock, a menu, the search and a typed address all get
the same answer:

* a person without any project comes to ``/new/``, which says what happens and
  opens the app once the project is made;
* a person with projects who has chosen none gets the list to choose from, and
  each choice opens the app;
* a ``?project=`` that does not exist or is not allowed is a plain 404, the
  same for both, so it never tells whether the project exists;
* a program gets JSON.

A project is never made or chosen silently.
"""

from __future__ import annotations

import re
from urllib.parse import urlencode

from django.utils.translation import gettext as _
from django.utils.translation import pgettext

#: At most this many projects are listed on the picker page.
PICKER_LIMIT = 50

#: The words every app's own API uses for this refusal.
NOT_AVAILABLE = "Project not available"

#: The workspace shell of an app and the content it loads:
#: ``/apps/workspace/<app>/`` and ``/apps/workspace/content/<app>/``.
_SHELL = re.compile(r"^/apps/workspace/(?:content/)?(?P<app>[^/]+)/$")

_PERSON_DESTINATIONS = ("document", "iframe", "frame")


def asks_for_page(request) -> bool:
    """Whether a person's browser opens this address, not a program.

    Browsers say so in ``Sec-Fetch-Dest``; without it the ``Accept`` header
    decides (``fetch`` and curl send ``*/*``). A page that comes through the
    site's own service worker (static/shared/sw.js) has the destination
    ``empty``, as a background request has, but the mode ``navigate``.
    """
    destination = request.headers.get("Sec-Fetch-Dest", "")
    if destination == "empty" and request.headers.get("Sec-Fetch-Mode") == "navigate":
        return True
    if destination:
        return destination in _PERSON_DESTINATIONS
    accept = request.headers.get("Accept", "")
    return "text/html" in accept and "application/json" not in accept


def _app_to_open(path: str):
    """The app whose page (or shell) is at ``path``, or ``None``."""
    from apps.infra.project_app.middleware_preparing import is_app_page
    from apps.infra.workspace_app.registry import get_module

    from .app_audience import app_for_path

    shell = _SHELL.match(path)
    if shell:
        return get_module(shell.group("app"))
    return get_module(app_for_path(path) or "") if is_app_page(path) else None


def project_answer(request, *, front_page_only: bool = False):
    """The answer instead of the app when its project is missing, else ``None``.

    ``front_page_only`` leaves the other addresses of an app alone: an app that
    declares no mount policy may serve public files next to its page.
    """
    if request.method not in ("GET", "HEAD"):
        return None
    module = _app_to_open(request.path)
    if module is None or not module.needs_project:
        return None
    in_shell = bool(_SHELL.match(request.path))
    if front_page_only and not in_shell and request.path != module.get_url():
        return None
    try:
        from scitex_sdk.app import project_context
    except ImportError:
        return None
    # The app's own resolver (``?project=``, else the stored choice), asked
    # without storing anything: the two cannot disagree. A provider that cannot
    # answer is not "no project"; the app reports it.
    state = project_context.resolve_active_project(request, remember=False).state
    if state == project_context.STATE_DENIED:
        return _not_available(request)
    if state != project_context.STATE_NONE:
        return None
    return ask_for_project(
        request,
        pgettext("app name", module.label),
        path=module.get_url() if in_shell else request.path,
    )


def _not_available(request):
    from django.http import JsonResponse
    from django.shortcuts import render

    if asks_for_page(request):
        message = _("This project is not available.")
        response = render(request, "404.html", {"message": message}, status=404)
    else:
        response = JsonResponse({"error": NOT_AVAILABLE}, status=404)
    response["Cache-Control"] = "no-store"
    return response


def ask_for_project(request, app_label: str, *, path: str | None = None):
    """``/new/``, or the list of projects; both lead on to the app at ``path``."""
    from django.shortcuts import redirect, render

    from apps.infra.project_app.services.project_scope import (
        accessible_projects,
        project_key,
    )
    from apps.infra.project_app.services.return_to_app import (
        new_project_url,
        with_project,
    )

    if not asks_for_page(request):
        return _not_available(request)
    path = path or request.path
    create_url = new_project_url(request, path)
    projects = list(accessible_projects(request.user)[:PICKER_LIMIT])
    if projects:
        query = "?" + urlencode(
            [(key, value) for key, values in request.GET.lists() for value in values]
        )
        choices = [
            {
                "name": project.name,
                "key": project_key(project),
                "href": with_project(path + query, project),
            }
            for project in projects
        ]
        response = render(
            request,
            "plugin_apps/pick_project.html",
            {
                "app_label": app_label,
                "choices": choices,
                "new_project_url": create_url,
            },
        )
    else:
        response = redirect(create_url)
    response["Cache-Control"] = "no-store"
    return response


# EOF
