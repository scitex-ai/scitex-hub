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
from django.utils.translation import pgettext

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


def launcher_apps(request):
    """Use Home's audience and availability rules, without developer-facing hints."""
    from apps.infra.llm_app.assistant.actions import resolve_project
    from apps.workspace.apps_app.views.launcher import (
        _build_tiles,
        apply_active_project,
    )

    tiles = _build_tiles(request)
    ref = request.GET.get("project", "").strip()
    if ref:
        apply_active_project(tiles, resolve_project(request.user, ref))
    return [
        {
            "id": tile["name"],
            "title": pgettext("app name", tile["label"]),
            "page_url": tile["launch_url"],
            "description": _("Find and use research datasets")
            if tile["name"] in {"dataset", "scitex-dataset"}
            else "",
        }
        for tile in tiles
        if tile.get("is_launchable")
        and not tile.get("is_add_slot")
        and not tile.get("is_link")
        and tile["launch_url"].startswith("/")
        and not tile["launch_url"].startswith("//")
    ]


def capability_context(request) -> dict:
    """The page's actions (or, with none, the first apps), once per request.

    The welcome screen and the pane's 「ここでできること」 tab both draw it.
    """
    if request is None:
        return {"capability_actions": [], "capability_apps": []}
    cached = getattr(request, "_page_capability_context", None)
    if cached is None:
        cached = _capability_context(request)
        request._page_capability_context = cached
    return cached


def _capability_context(request) -> dict:
    path = str(request.GET.get("ctx_path") or request.path)[:200]
    from apps.infra.llm_app.assistant.app_operations import operation_starters

    if path in {"/", "/apps/"} and getattr(
        getattr(request, "user", None), "is_authenticated", False
    ):
        return {
            "capability_actions": [],
            "capability_apps": launcher_apps(request),
            "launcher_guide": True,
        }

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


def pending_confirmations(request) -> list[dict]:
    """The user's calls on this page's project that wait for Confirm.

    A reload loses the pane's confirm card; the call itself is stored
    (``AssistantStep``, ``needs_confirmation``, within the confirm window), so
    the page carries it and the pane draws the card again (rehearsal 6).
    """
    if request is None or not getattr(request.user, "is_authenticated", False):
        return []
    import json
    from datetime import timedelta

    from django.utils import timezone, translation

    from apps.infra.llm_app.assistant.actions import (
        ActionContext,
        actions_for,
        resolve_project,
    )
    from apps.infra.llm_app.assistant.turn import confirm_texts
    from apps.infra.llm_app.models import AssistantStep
    from apps.infra.llm_app.views.chat_managed import CONFIRM_WINDOW_SECONDS

    path = str(request.GET.get("ctx_path") or request.path)[:200]
    ref = _selected_project(request, path)
    if not ref:
        return []
    steps = AssistantStep.objects.filter(
        user=request.user,
        project_ref=ref,
        status="needs_confirmation",
        created_at__gte=timezone.now() - timedelta(seconds=CONFIRM_WINDOW_SECONDS),
    ).order_by("created_at")
    if not steps.exists():
        return []
    ctx = ActionContext(
        request=request,
        user=request.user,
        project=resolve_project(request.user, ref),
        page=path,
    )
    by_name = {action.name: action for action in actions_for(ctx)}
    # The newest pending call per action and arguments (one card, not a pile).
    newest = {}
    for step in steps:
        newest[(step.name, json.dumps(step.arguments, sort_keys=True))] = step
    steps = sorted(newest.values(), key=lambda step: step.created_at)
    cards = []
    for step in steps:
        action = by_name.get(step.name)
        if action is None or not step.confirm_token:
            continue
        cards.append(
            {
                "token": step.confirm_token,
                "name": action.title,
                **confirm_texts(
                    action, action.title, translation.get_language(), step.arguments
                ),
            }
        )
    return cards


@register.simple_tag(takes_context=True)
def pending_confirmations_json(context) -> str:
    """JSON for ``data-ai-pending-confirmations`` (chat-mode.ts redraws the cards)."""
    import json

    try:
        cards = pending_confirmations(context.get("request"))
    except Exception:  # noqa: BLE001 - the pane must render regardless
        logging.getLogger(__name__).exception("pending confirmations unavailable")
        cards = []
    from django.utils.html import _json_script_escapes
    from django.utils.safestring import mark_safe

    # As json_script: <, > and & escaped, so the text cannot close the tag.
    return mark_safe(
        json.dumps(cards, ensure_ascii=False).translate(_json_script_escapes)
    )


@register.inclusion_tag(
    "global_base_partials/page_capabilities.html", takes_context=True
)
def page_capabilities(context):
    return capability_context(context.get("request"))


@register.inclusion_tag(
    "global_base_partials/page_capabilities.html", takes_context=True
)
def page_capabilities_tab(context):
    """The same list in the pane's fixed 「ここでできること」 tab.

    Always drawn, so the tab is never blank: a page with no registered
    actions says so in one line instead of inventing any.
    """
    return {**capability_context(context.get("request")), "capabilities_tab": True}


# EOF
