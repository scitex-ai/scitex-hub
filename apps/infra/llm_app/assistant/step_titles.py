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
    "hub.projects.validate": gettext_noop("Check a project name"),
    "hub.projects.export": gettext_noop("Pack the project for download"),
}


def shown_title(action, language: str | None = None) -> str:
    """The title of *action* for the user, in *language*."""
    plain = HUB_TITLES.get(action.operation)
    if plain is None:
        return action.title
    with translation.override(language or translation.get_language()):
        return gettext(plain)


# EOF
