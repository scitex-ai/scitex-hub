#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""What a user can do next in a project: one list, shared by every surface.

UX audit M2 (2026-12-04): a freshly created project landed on a bare README
viewer with no next step, and the home page kept asking to "Create project".
The project's get-started page and the home "Continue with <project>" card
both render these steps, so the two can never disagree.

Each step opens an app scoped to the project with ``?project=<owner>/<slug>``
(the same selector the launcher appends). A step whose app is not mounted in
this deploy is left out rather than shown as a dead link.
"""

from __future__ import annotations

from urllib.parse import urlencode

from django.urls import Resolver404, resolve, reverse
from django.utils.translation import gettext_lazy as _

#: (key, label, icon, app path). Keys are stable for tests and JS.
_APP_STEPS = (
    ("open-manuscript", _("Open manuscript"), "fas fa-file-lines", "/apps/writer/"),
    ("make-figure", _("Make a figure"), "fas fa-chart-line", "/apps/figrecipe/"),
    (
        "live-paper",
        _("See it as a Live Paper"),
        "fas fa-newspaper",
        "/apps/live-paper/",
    ),
)

#: The view the ``/<owner>/<slug>/`` catch-all resolves to; an app path that
#: lands there is not a mounted app.
_PROJECT_CATCH_ALL = "project_app:detail"


def _is_mounted(path: str) -> bool:
    try:
        return resolve(path).view_name != _PROJECT_CATCH_ALL
    except Resolver404:
        return False


def project_next_steps(project) -> list[dict]:
    """The next steps for ``project``, the first one primary."""
    selector = f"{project.owner.username}/{project.slug}"
    steps = [
        {
            "key": key,
            "label": label,
            "icon": icon,
            "href": f"{path}?{urlencode({'project': selector})}",
        }
        for key, label, icon, path in _APP_STEPS
        if _is_mounted(path)
    ]
    steps.append(
        {
            "key": "bring-paper",
            "label": _("Add my own files"),
            "icon": "fas fa-file-import",
            "href": f"{reverse('bring_paper')}?{urlencode({'project': selector})}",
        }
    )
    steps.append(
        {
            "key": "browse-files",
            "label": _("Browse files"),
            "icon": "fas fa-folder-open",
            "href": f"/{selector}/",
        }
    )
    for index, step in enumerate(steps):
        step["is_primary"] = index == 0
    return steps


# EOF
