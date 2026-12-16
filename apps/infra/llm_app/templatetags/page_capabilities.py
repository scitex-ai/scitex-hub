#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""``{% page_capabilities %}`` — "What can I do here?" in the chat welcome pane.

Lists the actions registered for the page the chat floats over (``ctx_path``
of the embedded chat), or for the chat's own page. A page with no registered
actions gets the first apps of the site instead. The rows are the same ones
``GET /api/v1/hub/capabilities`` serves; no language model is involved.
"""

from __future__ import annotations

import logging

from django import template
from django.utils.translation import gettext as _

from apps.infra.workspace_app import capabilities

register = template.Library()

MAX_ITEMS = 4
MAX_APPS = 4


def how_do_i(title: str) -> str:
    """The question one tap on an action sends: "How do I create a project?"."""
    task = title[:1].lower() + title[1:] if title[1:2].islower() else title
    return _("How do I %(task)s?") % {"task": task}


def _selected_project(request, path: str) -> str:
    """``owner/slug`` of the user's own project the page shows, or "".

    The page's own ``?project=``; the agent panel's chat frame passes the
    page path without its query and names the project in its own ``project``
    parameter (``_site-dock/chat-float.ts`` ``embedUrl``).
    """
    from urllib.parse import parse_qs, urlsplit

    from apps.infra.llm_app.assistant.actions import resolve_project

    user = getattr(request, "user", None)
    if not getattr(user, "is_authenticated", False):
        return ""
    ref = (parse_qs(urlsplit(path).query).get("project") or [""])[0]
    ref = ref or str(request.GET.get("project") or "")
    project = resolve_project(user, ref) if ref else None
    return f"{project.owner.username}/{project.slug}" if project else ""


def capability_context(request) -> dict:
    if request is None:
        return {"capability_actions": [], "capability_apps": []}
    path = str(request.GET.get("ctx_path") or request.path)[:200]
    from apps.infra.llm_app.assistant.app_operations import operation_starters

    # An opted-in app page offers its own operations as cards the AI runs.
    try:
        actions = operation_starters(
            path, user=request.user, project_ref=_selected_project(request, path)
        )
    except Exception:  # noqa: BLE001 - the welcome pane must render regardless
        logging.getLogger(__name__).exception("assistant starters unavailable")
        actions = []
    if actions:
        return {"capability_actions": actions, "capability_apps": []}
    module = capabilities.current_app(path)
    if module is not None:
        actions = capabilities.action_rows(module, 0, on_this_page=True)[:MAX_ITEMS]
        actions = [{**row, "prompt": how_do_i(row["title"])} for row in actions]
    apps = []
    if not actions:
        shown = {
            m.name
            for m in capabilities.public_modules()
            if m.show_in_launcher and m.ai_hint
        }
        apps = [row for row in capabilities.app_rows() if row["id"] in shown]
        apps = apps[:MAX_APPS]
    return {"capability_actions": actions, "capability_apps": apps}


@register.inclusion_tag(
    "global_base_partials/page_capabilities.html", takes_context=True
)
def page_capabilities(context):
    return capability_context(context.get("request"))


# EOF
