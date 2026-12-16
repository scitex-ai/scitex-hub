"""Live Paper's manifest action texts, marked for the Hub's catalog.

``manifest.json`` is data, so ``makemessages`` cannot see its strings; listing
them here keeps the Japanese entries in ``locale/ja`` from being dropped as
unused. ``workspace_app.capabilities.action_rows`` translates them at request
time (the welcome cards and the agent panel's page guide).
"""

from django.utils.translation import gettext_noop

MANIFEST_STRINGS = (
    gettext_noop("Read the paper"),
    gettext_noop("Open the compiled PDF with each claim marked."),
    gettext_noop("Trace a claim to its source"),
    gettext_noop("Select a claim to see the data and code it came from."),
)
