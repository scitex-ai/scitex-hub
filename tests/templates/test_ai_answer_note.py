"""Every chat says, at its input, that an AI's answer may contain errors."""

from pathlib import Path

import pytest
from django.template.loader import render_to_string
from django.utils import translation

ROOT = Path(__file__).resolve().parents[2]
CHATS = [
    ROOT / "templates/global_base_partials" / name
    for name in ("workspace_ai_pane.html", "global_ai_panel.html")
]


@pytest.mark.parametrize("chat", CHATS, ids=lambda p: p.name)
def test_the_note_stands_after_the_input(chat):
    # Arrange
    page = chat.read_text(encoding="utf-8")
    # Act
    after = page[page.index('id="stx-shell-ai-input"') :]
    # Assert
    assert after.count('{% include "chat/partials/answer_note.html" %}') == 1


def test_the_note_is_plain_text_in_english():
    # Arrange
    with translation.override("en"):
        # Act
        note = render_to_string("chat/partials/answer_note.html")
    # Assert
    assert "may contain errors. Check the source of important numbers." in note
