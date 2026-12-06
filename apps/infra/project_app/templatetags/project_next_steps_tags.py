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


@register.inclusion_tag("onboarding/project_next_steps.html")
def continue_project_card(project):
    return {
        "project": project,
        "steps": project_next_steps(project),
        "eyebrow": _("Your project"),
        "title": _("Continue with %(name)s") % {"name": project.name},
        "lead": "",
        "surface": "continue",
    }
