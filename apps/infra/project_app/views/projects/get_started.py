#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""``/<owner>/<slug>/get-started/`` — where a freshly created project lands.

UX audit M2 (2026-12-04): creation used to end on a bare README viewer with
no next step. This page names the project and offers the next steps (open the
manuscript, make a figure, see the Live Paper, browse files), each scoped to
the project with ``?project=``.

A creation's last step may still be running when the user lands here
(project_setup_background). The page then says the project is almost ready
and loads once more when it is; the next steps already work, since an app
opened meanwhile waits on "Preparing your project".
"""

from __future__ import annotations

from django.shortcuts import render
from django.utils.translation import gettext as _

from ...decorators import project_access_required
from ...middleware_preparing import RELOAD_AFTER_SECONDS
from ...services.next_steps import project_next_steps
from ...services.project_readiness import is_preparing


@project_access_required
def project_get_started(request, username, slug):
    project = request.project
    preparing = is_preparing(project)
    if preparing:
        title = _("%(name)s is almost ready") % {"name": project.name}
        lead = _(
            "You can pick where to start now; the app opens as soon as the "
            "project is ready."
        )
    else:
        title = _("%(name)s is ready") % {"name": project.name}
        lead = _(
            "Pick where to start. Every app opens inside this project, and "
            "it is now your active project."
        )
    response = render(
        request,
        "project_app/projects/get_started.html",
        {
            "project": project,
            "steps": project_next_steps(project),
            "eyebrow": _("Project created"),
            "title": title,
            "lead": lead,
            "preparing": preparing,
            "reload_after_seconds": RELOAD_AFTER_SECONDS,
        },
    )
    if preparing:
        response["Cache-Control"] = "no-store"
        response["Retry-After"] = str(RELOAD_AFTER_SECONDS)
    return response


# EOF
