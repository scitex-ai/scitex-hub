"""A question the AI service failed on is not left open in the history.

Dev, 2026-12-22: "a smooth sine curve" failed at the provider. The next
message asked for a line chart of other numbers, and the model drew the sine
curve: the failed question stood unanswered right before the new one.
"""

from apps.infra.llm_app.views.chat_prompt import UNANSWERED_NOTE, _history_messages

NOTE = {"role": "assistant", "content": UNANSWERED_NOTE}


def _turn(role, text):
    return {"role": role, "text": text}


def _sent(*turns, budget=1000):
    return _history_messages(list(turns), budget_tokens=budget)


def test_a_question_followed_by_another_is_marked_unanswered():
    # Arrange
    turns = [_turn("user", "sine"), _turn("user", "line"), _turn("assistant", "Done.")]
    # Act
    sent = _sent(*turns)
    # Assert
    assert sent == [
        {"role": "user", "content": "sine"},
        NOTE,
        {"role": "user", "content": "line"},
        {"role": "assistant", "content": "Done."},
    ]


def test_the_last_question_of_the_history_is_marked_unanswered():
    # Arrange: the new message comes after the history.
    turns = [_turn("user", "hello"), _turn("assistant", "Hi."), _turn("user", "sine")]
    # Act
    sent = _sent(*turns)
    # Assert
    assert sent[-1] == NOTE


def test_an_answered_conversation_is_sent_as_it_is():
    # Arrange
    turns = [_turn("user", "hello"), _turn("assistant", "Hi.")]
    # Act
    sent = _sent(*turns)
    # Assert
    assert sent == [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "Hi."},
    ]


def test_an_empty_history_stays_empty():
    # Arrange
    turns = []
    # Act
    sent = _sent(*turns)
    # Assert
    assert sent == []


def test_the_note_is_not_sent_without_its_question():
    # Arrange: a budget that holds the last question only.
    turns = [_turn("user", "x" * 3000), _turn("user", "sine")]
    # Act
    sent = _sent(*turns, budget=60)
    # Assert
    assert sent == [{"role": "user", "content": "sine"}, NOTE]


# EOF
