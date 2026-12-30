#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Returning to the app a user started "New project" from.

An app's "New project" entry opens ``/new/?next=<the app's path>``. After the
project is made, ``/new/`` sends the user back to that path with the new
project open, through the same ``?project=<owner>/<slug>`` parameter every
app page already reads (``project_scope.PROJECT_QUERY_PARAM``).

``next`` is a local path only: anything that could leave the site
(``https://evil.example/``, ``//evil.example/``) is ignored, and the user
lands where they did before ``next`` existed.

A project made for an app does not receive the generic first-project
samples (``data/sample.csv`` and the starter analysis): ``data/`` holds the
user's primary sources only (operator rule, 2026-12-16).
"""

from __future__ import annotations

import logging
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.urls import NoReverseMatch, reverse
from django.utils.http import url_has_allowed_host_and_scheme

from .project_scope import PROJECT_QUERY_PARAM, project_key

logger = logging.getLogger(__name__)

NEXT_PARAM = "next"
#: The creation page's path, used where its route is not mounted.
NEW_PROJECT_PATH = "/new/"

#: ``/apps/<name>/...``: a page of one app (not the ``/apps/`` launcher).
_APP_PATH = re.compile(r"^/apps/[^/?#]+/")


def safe_next(request, value) -> str:
    """``value`` when it is a path on this site, else ``""``."""
    if not value or not value.startswith("/"):
        return ""
    if not url_has_allowed_host_and_scheme(
        value,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return ""
    return value


def is_app_path(path: str) -> bool:
    """Whether ``path`` is a page of an app (``/apps/<name>/...``)."""
    return bool(_APP_PATH.match(path or ""))


def with_project(path: str, project) -> str:
    """``path`` with ``project`` selected, its other query parameters kept."""
    parts = urlsplit(path)
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key != PROJECT_QUERY_PARAM
    ]
    query.append((PROJECT_QUERY_PARAM, project_key(project)))
    return urlunsplit(("", "", parts.path, urlencode(query), parts.fragment))


def return_address(request, project) -> str:
    """Where the submitted ``next`` leads with ``project`` open, or ``""``."""
    path = safe_next(request, request.POST.get(NEXT_PARAM, ""))
    return with_project(path, project) if path else ""


def next_app_context(path: str) -> dict:
    """What /new/ says about the app it leads to, for its template.

    ``next_app`` is that app's name ("" without one), ``next_app_needs_project``
    whether the app cannot open without a project.
    """
    from django.utils.translation import pgettext

    from apps.infra.workspace_app.registry import get_module
    from apps.workspace.apps_app.services.app_audience import app_for_path

    module = get_module(app_for_path(urlsplit(path).path) or "") if path else None
    if module is None:
        return {"next_app": "", "next_app_needs_project": False}
    return {
        "next_app": pgettext("app name", module.label),
        "next_app_needs_project": module.needs_project,
    }


def new_project_url(request, path: str = "") -> str:
    """The "New project" link for this page: back here afterwards on an app page.

    ``path`` is the page to come back to when it is not this one.

    Runs for every page (workspace_context), so it never raises: a URL
    configuration without the ``project_create`` route (a test's own urlconf,
    a leaf site) gets the literal ``/new/`` the templates used before.
    """
    try:
        url = reverse("project_create")
    except NoReverseMatch:
        logger.debug("No project_create route; using %s", NEW_PROJECT_PATH)
        url = NEW_PROJECT_PATH
    path = path or request.path
    if not is_app_path(path):
        return url
    kept = [
        (key, value)
        for key, values in request.GET.lists()
        if key != PROJECT_QUERY_PARAM
        for value in values
    ]
    here = path + ("?" + urlencode(kept) if kept else "")
    return url + "?" + urlencode({NEXT_PARAM: here})


# EOF
