"""What a step of the pane is called for the person reading it.

The Hub's own operations describe themselves for the API docs ("A file's
metadata and a 15-minute signed download_url"), and in English. A user of a
Japanese chat read exactly that above the answer (dev, 2026-12-23). Here they
have a short title in plain words, shown in the user's language. An app's
operation brings its own title and keeps it.
"""

from __future__ import annotations

from django.utils import translation
from django.utils.translation import gettext, gettext_noop

#: Operation id -> its title. ``tests/apps/llm_app/test_step_titles.py`` fails
#: for an operation of the Hub's projects and files that has none.
HUB_TITLES = {
    "hub.files.list": gettext_noop("Look at the project's files"),
    "hub.files.get": gettext_noop("Open a file"),
    "hub.files.create": gettext_noop("Create a file"),
    "hub.files.update": gettext_noop("Change a file"),
    "hub.files.delete": gettext_noop("Delete a file"),
    "hub.files.move": gettext_noop("Move a file"),
    "hub.files.copy": gettext_noop("Copy a file"),
    "hub.files.grade": gettext_noop("Set who may read a file"),
    "hub.projects.list": gettext_noop("Look at your projects"),
    "hub.projects.get": gettext_noop("Look at a project"),
    "hub.projects.create": gettext_noop("Create a project"),
    "hub.projects.update": gettext_noop("Change a project's settings"),
    "hub.projects.delete": gettext_noop("Delete a project"),
    "hub.projects.rename": gettext_noop("Rename a project"),
    "hub.projects.reset": gettext_noop("Reset the project to its start"),
    "hub.projects.start-over": gettext_noop("Start over and keep the sources"),
    "hub.projects.validate": gettext_noop("Check a project name"),
    "hub.projects.export": gettext_noop("Pack the project for download"),
}

#: A SciTeX tool of the container or the skill reader has only its technical
#: name ("figrecipe_plt_line"); its group says what it does.
GROUP_TITLES = {
    "plt": gettext_noop("Draw a figure"),
    "figrecipe": gettext_noop("Draw a figure"),
    "writer": gettext_noop("Work on the manuscript"),
    "clew": gettext_noop("Trace where values come from"),
    "dataset": gettext_noop("Work with datasets"),
    "scholar": gettext_noop("Search the literature"),
    "io": gettext_noop("Read or write data"),
    "stats": gettext_noop("Calculate statistics"),
    "session": gettext_noop("Run an analysis"),
    "template": gettext_noop("Use a template"),
    "notebook": gettext_noop("Work on a notebook"),
}
READ_GUIDE = gettext_noop("Read the guide")
LOOK_UP = gettext_noop("Look something up")


def _tool_title(action) -> str | None:
    if action.operation or action.title != action.name:
        return None  # an app's operation brings its own title
    if "skill" in action.name:
        return READ_GUIDE
    if getattr(action, "container", False) and not action.needs_edit:
        return LOOK_UP
    return GROUP_TITLES.get(action.package)


def shown_title(action, language: str | None = None) -> str:
    """The title of *action* for the user, in *language*."""
    plain = HUB_TITLES.get(action.operation) or _tool_title(action)
    if plain is None:
        return action.title
    with translation.override(language or translation.get_language()):
        return gettext(plain)


# EOF
