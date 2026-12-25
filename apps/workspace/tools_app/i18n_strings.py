"""Tools's manifest texts, marked for the Hub's catalog.

``manifest.json`` is data, so ``makemessages`` cannot see its strings; listing
them here keeps the Japanese entries in ``locale/ja`` from being dropped as
unused. ``workspace_app.capabilities.app_rows`` translates them at request
time (the agent panel's 「ここでできること」 list).
"""

from django.utils.translation import gettext_noop, pgettext_noop

# The app's label and ai_hint: the pane's app rows
# (``capabilities.app_rows``) translate them at request time.
APP_STRINGS = (
    pgettext_noop("app name", "Tools"),
    gettext_noop(
        "Research utility tools: image processing, PDF manipulation, text formatting, citation scraping, and more."
    ),
    pgettext_noop("app name", "Image Tools"),
    gettext_noop(
        "Crop, resize, convert and combine figures; color picker and CSV plot viewer."
    ),
    pgettext_noop("app name", "PDF Tools"),
    gettext_noop("Merge, split, compress and convert PDFs; extract text and figures."),
    pgettext_noop("app name", "Text Tools"),
    gettext_noop(
        "DOCX to LaTeX, JSON, diff, Markdown and Mermaid rendering, citation scraping."
    ),
    pgettext_noop("app name", "Developer Tools"),
    gettext_noop(
        "Repository concatenation, QR codes, element inspector and plot tester."
    ),
    pgettext_noop("app name", "Video and Audio"),
    gettext_noop("Video editing, GIF making and audio transcription."),
)
