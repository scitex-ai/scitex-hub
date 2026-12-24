"""Every chat says, at its input, that an AI's answer may contain errors."""

from pathlib import Path

import pytest
from django.template.loader import render_to_string
from django.utils import translation

ROOT = Path(__file__).resolve().parents[2]
INPUT = 'id="stx-shell-ai-input"'
#: Every template of the Hub with a chat input, so that a new one is not forgotten.
CHATS = sorted(
    page
    for folder in ("templates", "apps")
    for page in (ROOT / folder).rglob("*.html")
    if INPUT in page.read_text(encoding="utf-8")
)


@pytest.mark.parametrize("chat", CHATS, ids=lambda p: p.name)
def test_the_note_stands_after_the_input(chat):
    # Arrange
    page = chat.read_text(encoding="utf-8")
    # Act
    after = page[page.index(INPUT) :]
    # Assert
    assert after.count('{% include "chat/partials/answer_note.html" %}') == 1


def test_the_welcome_view_says_it_at_its_own_input():
    """It covers the other input until the first question is sent."""
    # Arrange
    page = (ROOT / "templates/global_base_partials/workspace_chat_pane.html").read_text(
        encoding="utf-8"
    )
    # Act
    block = page[page.index("data-dock-avoid") : page.index('id="chat-welcome-input"')]
    # Assert
    assert block.count('{% include "chat/partials/answer_note.html" %}') == 1


def test_the_note_is_plain_text_in_english():
    # Arrange
    with translation.override("en"):
        # Act
        note = render_to_string("chat/partials/answer_note.html")
    # Assert
    assert "may contain errors. Check the source of important numbers." in note


def test_the_known_chats_are_among_them():
    # Arrange
    known = {"workspace_ai_pane.html", "global_ai_panel.html", "shell.html"}
    # Act
    found = {page.name for page in CHATS}
    # Assert
    assert known <= found


def test_the_shell_of_the_apps_says_it_too():
    # Arrange
    import scitex_sdk.ui

    shell = Path(scitex_sdk.ui.__file__).parent / (
        "templates/scitex_sdk/ui/standalone_shell.html"
    )
    page = shell.read_text(encoding="utf-8")
    # Act
    after = page[page.index(INPUT) :]
    # Assert
    assert "stx-shell-ai-answer-note" in after
