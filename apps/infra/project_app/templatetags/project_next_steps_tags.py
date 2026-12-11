#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""``{% continue_project_card project %}`` — the home card once a project exists.

UX audit M2 (2026-12-04): after creating a project, home still showed the
"Create project" welcome. A user with an active project now sees "Continue
with <project>" and the same next steps the project's get-started page
offers (services/next_steps.py), in the same onboarding panel.
"""

from __future__ import annotations

from django import template
from django.utils.translation import gettext as _

from ..services.next_steps import project_next_steps

register = template.Library()


@register.inclusion_tag("onboarding/project_next_steps.html", takes_context=True)
def continue_project_card(context, project):
    """The collapsed home row; only for a newcomer who has not pressed its x."""
    from apps.workspace.apps_app.services.first_run import should_show_continue_card

    user = getattr(context.get("request"), "user", None)
    if user is None or not user.is_authenticated or not should_show_continue_card(user):
        return {}
    return {
        "project": project,
        "csrf_token": context.get("csrf_token"),
        "build_id": context.get("build_id", ""),
        "steps": project_next_steps(project),
        "eyebrow": _("Your project"),
        # The project identifier (owner/name), never a free-text title.
        "title": _("Continue with %(name)s")
        % {"name": f"{project.owner.username}/{project.slug}"},
        "lead": "",
        "surface": "continue",
    }
