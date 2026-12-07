#!/usr/bin/env python3
"""``{% page_api %}`` — the header's "API" control: this page's operations.

Each row is an SDK catalogue entry (method, path, auth, purpose) linking to
its entry on the Web API docs page, where the curl / Python / CLI / MCP
examples are. A page whose app has no operations renders nothing.
"""

from __future__ import annotations

from django import template

from apps.infra.public_app.services import api_catalog

register = template.Library()


@register.inclusion_tag(
    "global_base_partials/global_header/api_menu.html", takes_context=True
)
def page_api(context):
    request = context.get("request")
    if request is None:
        return {"api_entries": []}
    entries = api_catalog.page_entries(request.path, api_catalog.base_url_of(request))
    return {"api_entries": entries, "api_docs_path": api_catalog.DOCS_PATH}


# EOF
