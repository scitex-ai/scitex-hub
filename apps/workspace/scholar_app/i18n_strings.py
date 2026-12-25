"""Scholar's manifest texts, marked for the Hub's catalog.

``manifest.json`` is data, so ``makemessages`` cannot see its strings; listing
them here keeps the Japanese entries in ``locale/ja`` from being dropped as
unused. ``workspace_app.capabilities.app_rows`` translates them at request
time (the agent panel's 「ここでできること」 list).
"""

from django.utils.translation import gettext_noop, pgettext_noop

# The app's label and ai_hint: the pane's app rows
# (``capabilities.app_rows``) translate them at request time.
APP_STRINGS = (
    pgettext_noop("app name", "Scholar"),
    gettext_noop(
        "Literature management: search papers (CrossRef/OpenAlex/Semantic Scholar), manage bibliography, explore citation graphs, download PDFs."
    ),
)
