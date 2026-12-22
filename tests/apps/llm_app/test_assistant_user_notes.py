"""What the user must do is said by the pane, whatever the model answers."""

import json

import pytest

from apps.infra.llm_app.assistant.user_notes import collect, followed_by


@pytest.mark.parametrize(
    "results, notes",
    [
        ([{"user_note": "Add a key."}, {"user_note": "Add a key."}], ["Add a key."]),
        ([{"user_note": "A"}, {"ok": True}, {"user_note": "B"}], ["A", "B"]),
        ([{"user_note": " "}, {"user_note": 5}, "text", None], []),
    ],
)
def test_each_note_is_kept_once(results, notes):
    # Arrange
    found = []
    # Act
    for result in results:
        collect(found, result)
    # Assert
    assert found == notes


@pytest.mark.parametrize(
    "text, notes, shown",
    [
        ("An answer.\n", [], "An answer.\n"),
        ("An answer.\n", ["Add a key."], "An answer.\n\nAdd a key."),
        ("An answer.", ["Add a key."], "An answer.\n\nAdd a key."),
        ("", ["Add a key."], "Add a key."),
    ],
)
def test_the_notes_follow_the_answer(text, notes, shown):
    # Arrange
    given = list(notes)
    # Act
    result = followed_by(text, given)
    # Assert
    assert result == shown
