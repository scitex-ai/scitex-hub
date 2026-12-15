#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""``/<owner>/<slug>/get-started/`` — where a freshly created project lands.

UX audit M2 (2026-12-04): creation used to end on a bare README viewer with
no next step. This page names the project and offers the next steps (open the
manuscript, make a figure, see the Live Paper, browse files), each scoped to
the project with ``?project=``.
"""

from __future__ import annotations

from django.shortcuts import render
from django.utils.translation import gettext as _

from ...decorators import project_access_required
from ...services.next_steps import project_next_steps


@project_access_required
def project_get_started(request, username, slug):
    project = request.project
    return render(
        request,
        "project_app/projects/get_started.html",
        {
            "project": project,
            "steps": project_next_steps(project),
            "eyebrow": _("Project created"),
            "title": _("%(name)s is ready") % {"name": project.name},
            "lead": _(
                "Pick where to start. Every app opens inside this project, and "
                "it is now your active project."
            ),
        },
    )


# EOF
