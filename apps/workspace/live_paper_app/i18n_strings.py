"""Live Paper's manifest action texts, marked for the Hub's catalog.

``manifest.json`` is data, so ``makemessages`` cannot see its strings; listing
them here keeps the Japanese entries in ``locale/ja`` from being dropped as
unused. ``workspace_app.capabilities.action_rows`` translates them at request
time (the welcome cards and the agent panel's page guide).
"""

from django.utils.translation import gettext_noop, pgettext_noop

MANIFEST_STRINGS = (
    gettext_noop("Read the paper"),
    gettext_noop("Open the compiled PDF with each claim marked."),
    gettext_noop("Trace a claim to its source"),
    gettext_noop("Select a claim to see the data and code it came from."),
)

# The app's label and ai_hint: the pane's app rows
# (``capabilities.app_rows``) translate them at request time.
APP_STRINGS = (
    pgettext_noop("app name", "Live Paper"),
    gettext_noop(
        "Read your compiled paper with each claim traced to its source data and code (provenance)."
    ),
)
