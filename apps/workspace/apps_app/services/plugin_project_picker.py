#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Project picker for page navigations to project-scope plugin apps.

A project-scope app (manifest ``scope: "project"`` or ``mount_policy.
requires_project``) cannot open without a Hub project. When a browser
navigates to one with no resolvable project (the "All Projects" selection,
or a ``?project=`` the user cannot open), the leaf answers a bare JSON 404.
The generic mount guard sends such navigations here instead: an in-shell
page listing the user's projects (each link re-opens the same app URL with
``?project=``) plus "Create project". API and XHR requests are untouched and
keep the leaf's JSON. No app is named in this module.
"""

from __future__ import annotations

from urllib.parse import urlencode

#: At most this many projects are listed on the picker page.
PICKER_LIMIT = 50


def project_resolves(request) -> bool:
    """Whether the leaf will find a project for this request.

    Asks the SDK's own resolver (explicit ``?project=``, else the stored
    choice) with ``remember=False``, so the guard and the leaf cannot
    disagree and the check persists nothing. The hub's display fallback
    (first owned project) is deliberately NOT used: no leaf uses it, which
    is exactly how an "All Projects" user reached the leaf's JSON 404.
    An unavailable provider is not "no project"; the leaf reports it.
    """
    try:
        from scitex_sdk.app import project_context
    except ImportError:
        return True
    resolution = project_context.resolve_active_project(request, remember=False)
    return resolution.ok or resolution.state == project_context.STATE_UNAVAILABLE


def pick_project_response(request, app_label: str):
    """The in-shell project picker, or ``/new/`` when there is nothing to pick.

    Both "Create project" and the no-project redirect carry ``?next=`` this
    app URL, so the user comes back here with the new project open.
    """
    from django.shortcuts import redirect, render

    from apps.infra.project_app.services.project_scope import (
        PROJECT_QUERY_PARAM,
        accessible_projects,
        project_key,
    )
    from apps.infra.project_app.services.return_to_app import new_project_url

    projects = list(accessible_projects(request.user)[:PICKER_LIMIT])
    if not projects:
        return redirect(new_project_url(request))
    kept = [
        (key, value)
        for key, values in request.GET.lists()
        if key != PROJECT_QUERY_PARAM
        for value in values
    ]
    choices = [
        {
            "name": project.name,
            "key": project_key(project),
            "href": request.path
            + "?"
            + urlencode(kept + [(PROJECT_QUERY_PARAM, project_key(project))]),
        }
        for project in projects
    ]
    response = render(
        request,
        "plugin_apps/pick_project.html",
        {
            "app_label": app_label,
            "choices": choices,
            "new_project_url": new_project_url(request),
        },
    )
    response["Cache-Control"] = "no-store"
    return response
