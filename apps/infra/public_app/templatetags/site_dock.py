#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""``{% site_dock %}`` — render the site-wide dock for the current request.

Used by ``templates/global_base.html`` on every hub page, and by
``SiteDockMiddleware`` for leaf pages that do not extend the base template.
"""

from django import template

from apps.infra.workspace_app.site_dock import dock_rows, should_render_dock
from apps.workspace.apps_app.services.launcher_dock import DOCK_CAPACITY

register = template.Library()


def dock_context(request) -> dict:
    """Context for ``global_base_partials/site_dock.html``."""
    if request is None or not should_render_dock(request):
        return {"site_dock_items": None, "site_dock_enabled": False}
    from apps.infra.workspace_app.context_processors import linked_project

    favorites, items = dock_rows(request.path, request.user)
    return {
        "site_dock_favorites": favorites,
        "site_dock_items": items,
        "site_dock_capacity": DOCK_CAPACITY,
        "site_dock_enabled": True,
        # An app's own document (Writer, Scholar) has no <body> of ours to say
        # which project its address names; the dock beside it does.
        "site_dock_project": linked_project(request),
        # The chat starts open for signed-in users (agent-panel-state.ts).
        "site_dock_signed_in": request.user.is_authenticated,
    }


@register.inclusion_tag("global_base_partials/site_dock.html", takes_context=True)
def site_dock(context):
    data = dock_context(context.get("request"))
    # Cache-buster for the dock stylesheet (config.context_processors.cache_buster).
    data["build_id"] = context.get("build_id", "")
    return data
