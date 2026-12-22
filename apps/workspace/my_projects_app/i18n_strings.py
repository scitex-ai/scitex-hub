"""My Projects' manifest action texts, marked for the Hub's catalog.

``manifest.json`` is data, so ``makemessages`` cannot see its strings; listing
them here keeps the Japanese entries in ``locale/ja`` from being dropped as
unused. ``workspace_app.capabilities.action_rows`` translates them at request
time (the welcome cards and the agent panel's 「ここでできること」 list).
"""

from django.utils.translation import gettext_noop, pgettext_noop

MANIFEST_STRINGS = (
    gettext_noop("Create a project"),
    gettext_noop("Start a project with its own files and history."),
    gettext_noop("See your projects"),
    gettext_noop("List the projects you own or work on."),
    gettext_noop("Browse a project's files"),
    gettext_noop("Look through the folders and files of a project."),
    gettext_noop("Upload a file"),
    gettext_noop("Add data or code to a project."),
    gettext_noop("Download a project"),
    gettext_noop("Get all files of a project as one zip."),
    gettext_noop("Make a project public or private"),
    gettext_noop("Change who can see a project."),
)

# The app's label and ai_hint: the pane's app rows
# (``capabilities.app_rows``) translate them at request time.
APP_STRINGS = (
    pgettext_noop("app name", "My Projects"),
    gettext_noop("User dashboard: profile, projects, and current project workspace."),
)
