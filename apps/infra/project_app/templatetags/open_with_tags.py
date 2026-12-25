"""``{% open_with_menu project [file_path] %}``: the "Open with" dropdown.

The rows come from the installed apps' manifests
(``apps.workspace.apps_app.services.open_with``); the menu renders nothing
when no app can open the project or file.
"""

from __future__ import annotations

from django import template

register = template.Library()


@register.inclusion_tag("project_app/partials/open_with_menu.html", takes_context=True)
def open_with_menu(context, project, file_path=None):
    """Render the menu for ``project`` (or one of its files) for this viewer."""
    from apps.workspace.apps_app.services.open_with import open_with_entries

    viewer = getattr(context.get("request"), "user", None)
    if viewer is None:
        return {"open_with_entries": []}
    return {"open_with_entries": open_with_entries(project, viewer, file_path)}
