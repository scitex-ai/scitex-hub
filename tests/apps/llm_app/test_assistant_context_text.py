"""The pane can show the text the AI was given, in the order it was given (uid 2821)."""

import pytest

from apps.infra.llm_app.assistant import context_text as ct
from tests.apps.llm_app.test_assistant_context_usage import (
    QUESTION,
    _action,
    _GroqLike,
    _pane_events,
    with_tools,
)

SENT = [
    {"role": "system", "content": "Fixed instructions."},
    {"role": "user", "content": "first question"},
    {"role": "assistant", "content": "first answer"},
    {"role": "system", "content": "The model was changed."},
    {
        "role": "user",
        "content": [
            {"type": "text", "text": "what is this?"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
        ],
    },
]


def _sections(messages=SENT, actions=()) -> list[dict]:
    return ct.context_text_event(messages, actions)["sections"]


def test_the_pieces_come_in_the_order_they_are_sent():
    # Arrange
    actions = [_action("plot", "figrecipe")]
    # Act
    parts = [section["part"] for section in _sections(actions=actions)]
    # Assert
    assert parts == ["instructions", "tools", "history", "history", "note", "message"]


def test_an_image_is_named_not_copied():
    # Arrange
    messages = SENT
    # Act
    text = _sections(messages)[-1]["text"]
    # Assert
    assert text == "what is this?\n[image]"


def test_a_long_piece_says_how_much_is_not_shown():
    # Arrange
    messages = [{"role": "system", "content": "x" * (ct.MAX_SECTION_CHARS + 7)}]
    # Act
    section = _sections(messages)[0]
    # Assert
    assert (len(section["text"]), section["cut"]) == (ct.MAX_SECTION_CHARS, 7)


def test_a_very_long_conversation_loses_its_oldest_text_first():
    # Arrange
    turn = {"role": "user", "content": "y" * ct.MAX_SECTION_CHARS}
    messages = [SENT[0], *[turn] * 10, {"role": "user", "content": "now"}]
    # Act
    sections = _sections(messages)
    # Assert
    assert (sections[1]["text"], sections[-1]["text"]) == ("", "now")


@pytest.mark.django_db(transaction=True)
@with_tools
def test_the_text_shown_is_the_text_the_ai_received(default_destination):
    # Arrange
    replies = [{"content": "Three."}]
    # Act
    with _GroqLike(replies) as provider:
        events = _pane_events(provider.base, default_destination, "ctx-text")
        received = provider.requests[0]["messages"]
    shown = next(e for e in events if e["type"] == "context_text")["sections"]
    # Assert
    assert (shown[0]["text"], shown[-1]["text"]) == (received[0]["content"], QUESTION)
