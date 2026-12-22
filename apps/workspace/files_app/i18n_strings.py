"""Files' manifest action texts, marked for the Hub's catalog.

``manifest.json`` is data, so ``makemessages`` cannot see its strings; listing
them here keeps the Japanese entries in ``locale/ja`` from being dropped as
unused. ``workspace_app.capabilities.action_rows`` translates them at request
time (the welcome cards and the agent panel's 「ここでできること」 list).
"""

from django.utils.translation import gettext_noop, pgettext_noop

MANIFEST_STRINGS = (
    gettext_noop("Browse a folder"),
    gettext_noop("List the files and folders of a project directory."),
    gettext_noop("Open or download a file"),
    gettext_noop("Get a file's details and a download link."),
    gettext_noop("Upload a file"),
    gettext_noop("Add a file to a project."),
    gettext_noop("Create a file or folder"),
    gettext_noop("Start a new file or folder in a project."),
    gettext_noop("Move or rename"),
    gettext_noop("Move a file or folder, or give it a new name."),
    gettext_noop("Delete"),
    gettext_noop("Remove a file or folder."),
)

# The app's label and ai_hint: the pane's app rows
# (``capabilities.app_rows``) translate them at request time.
APP_STRINGS = (
    pgettext_noop("app name", "Files"),
    gettext_noop(
        "Browse and manage files across the user's whole workspace (Downloads, Recordings, proj/<project>)."
    ),
)
