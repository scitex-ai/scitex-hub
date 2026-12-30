"""``{% page_words_json %}``: short words the browser code shows, translated.

The file tree's menu and the ends of the AI's steps were English on a Japanese
page (dev, 2026-12-23). The code looks a word up by its English text
(``static/shared/ts/utils/page-words.ts``); a word that is not listed here, or
has no translation, stays English.
"""

from __future__ import annotations

from django import template
from django.utils.html import json_script
from django.utils.translation import gettext, gettext_noop, pgettext

register = template.Library()

#: workspace-files-tree/_handlers/ContextMenuItems.ts
FILE_MENU = (
    gettext_noop("Run"),
    gettext_noop("Cut"),
    gettext_noop("Copy"),
    gettext_noop("Paste"),
    gettext_noop("Rename"),
    gettext_noop("Delete"),
    gettext_noop("Download"),
    gettext_noop("Create Symlink"),
    gettext_noop("Extract Bundle"),
    gettext_noop("Add files"),
    gettext_noop("Add a folder"),
    gettext_noop("New File"),
    gettext_noop("New Folder"),
    gettext_noop("Undo"),
    gettext_noop("Redo"),
    gettext_noop("Filter"),
    gettext_noop("Refresh"),
    gettext_noop("Grade"),
    gettext_noop("Stage"),
    gettext_noop("Unstage"),
    gettext_noop("Discard"),
    gettext_noop("History"),
    gettext_noop("Diff"),
    gettext_noop("Stage All"),
    gettext_noop("Unstage All"),
    gettext_noop("Commit"),
    gettext_noop("Commit & Push"),
    gettext_noop("Push"),
    gettext_noop("Pull"),
)
#: workspace-viewer/: _ModeLabel.ts, _Draft.ts, _BinaryBar.ts, index.ts
FILE_VIEWER = (
    gettext_noop("Switch to Viewer"),
    gettext_noop("Switch to Editor"),
    gettext_noop("Show rendered markdown"),
    gettext_noop("Show raw markdown"),
    gettext_noop("Edit this file"),
    gettext_noop("Edit"),
    gettext_noop("Raw"),
    gettext_noop("Rendered"),
    gettext_noop("Saved"),
    gettext_noop("Replaced"),
    gettext_noop("Replace"),
    gettext_noop("No preview:"),
    gettext_noop("Choose a file of the same kind:"),
    gettext_noop("The file could not be saved. Please try again."),
    gettext_noop("The file could not be replaced. Please try again."),
    gettext_noop("Your changes to this file are not saved. Leave it without saving?"),
    gettext_noop("You can read this project, but not change it."),
    gettext_noop(
        "This file is not UTF-8 text. Editing it here would damage it: download it, or replace it."
    ),
    gettext_noop(
        "This kind of file cannot be edited here. Download it, or replace it."
    ),
    gettext_noop("This kind of file cannot be edited here. You can download it."),
)

#: _global-ai-chat/tool-tags.ts. ``assistant.reply_check`` knows a step line by
#: these words, in every language of the Hub.
STEP_ENDS = (
    gettext_noop("done"),
    gettext_noop("failed"),
    gettext_noop("timed out"),
    gettext_noop("not run (limit)"),
    gettext_noop("waiting for your confirmation"),
    gettext_noop("skipped"),
    gettext_noop("running"),
)

#: ui-action/question.ts: asked before a step presses or fills something.
STEP_QUESTION = (
    gettext_noop("Press this for you?"),
    gettext_noop("Fill this in for you?"),
    gettext_noop("The AI wants to press this on the page:"),
    gettext_noop("The AI wants to fill in this field on the page:"),
    gettext_noop("A program in your workspace wants to press this on the page:"),
    gettext_noop(
        "A program in your workspace wants to fill in this field on the page:"
    ),
    gettext_noop("Button or link"),
    gettext_noop("Field"),
    gettext_noop("Text to fill in"),
    gettext_noop("(empty)"),
    gettext_noop("Leads to"),
    gettext_noop("Under the heading"),
    gettext_noop(
        "Agree only if this is what you want. Without an answer within a minute, nothing is done."
    ),
    gettext_noop("Yes, this once"),
    gettext_noop("No, do not do it"),
)


def page_words() -> dict[str, str]:
    """English word -> the word in the page's language, where it is another one."""
    listed = (*FILE_MENU, *FILE_VIEWER, *STEP_ENDS, *STEP_QUESTION)
    shown = {word: gettext(word) for word in listed}
    # The names of the pane, not the roles a person can have.
    shown["Viewer"] = pgettext("pane", "Viewer")
    shown["Editor"] = pgettext("pane", "Editor")
    return {word: text for word, text in shown.items() if text != word}


@register.simple_tag
def page_words_json():
    return json_script(page_words(), "stx-page-words")
