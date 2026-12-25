#!/usr/bin/env python3
"""``{% page_api %}`` — the header's "API" control: this page's operations.

Each row is an SDK catalogue entry (method, path, auth, purpose) linking to
its own docs page (``/docs/api/<dist>/<operation_id>/``), where the curl /
Python / CLI / MCP examples are. A page whose app has no operations renders
nothing (rule API-P003).
"""

from __future__ import annotations

from django import template

from apps.infra.public_app.services import api_catalog

register = template.Library()


@register.filter
def example_language(languages, kind):
    """``{{ api_example_languages|example_language:kind }}``: the language the
    SDK catalogue names for an example kind (``plaintext`` if unnamed)."""
    return (languages or {}).get(kind, "plaintext")


@register.inclusion_tag(
    "global_base_partials/global_header/api_menu.html", takes_context=True
)
def page_api(context):
    from scitex_sdk.app.api_catalog import DOCS_API_ROOT

    request = context.get("request")
    if request is None:
        return {"api_entries": []}
    return {
        "api_entries": api_catalog.page_entries(
            request.path, getattr(request, "user", None)
        ),
        "api_docs_root": DOCS_API_ROOT,
    }


# EOF
