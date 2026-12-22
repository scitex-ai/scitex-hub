"""Writer's manifest action texts, marked for the Hub's catalog.

``manifest.json`` is data, so ``makemessages`` cannot see its strings; listing
them here keeps the Japanese entries in ``locale/ja`` from being dropped as
unused. ``workspace_app.capabilities.action_rows`` translates them at request
time (the welcome cards and the agent panel's 「ここでできること」 list).
"""

from django.utils.translation import gettext_noop, pgettext_noop

MANIFEST_STRINGS = (
    gettext_noop("Compile the manuscript to PDF"),
    gettext_noop("Build the PDF from the LaTeX source."),
    gettext_noop("Get the PDF and the log"),
    gettext_noop("Open the result of a finished compile."),
    gettext_noop("Edit the manuscript"),
    gettext_noop("Write each section in LaTeX with a live PDF preview."),
    gettext_noop("Add a reference"),
    gettext_noop("Add an entry to the bibliography and cite it."),
)

# The app's label and ai_hint: the pane's app rows
# (``capabilities.app_rows``) translate them at request time.
APP_STRINGS = (
    pgettext_noop("app name", "Writer"),
    gettext_noop("Scientific writing."),
)
