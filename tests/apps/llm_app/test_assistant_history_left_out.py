"""The pane says how many older messages no longer fit into the AI's context."""

import pytest

from apps.infra.llm_app.assistant import destinations
from apps.infra.llm_app.assistant.context_usage import clean_context_usage
from apps.infra.llm_app.views.chat_prompt import _history_messages, history_left_out
from tests.apps.llm_app.test_assistant_context_usage import (
    _event,
    _GroqLike,
    _pane_events,
    _usage,
)

#: About 100 tokens each.
LONG = "word " * 80


def _turns(count: int, text: str = LONG) -> list[dict]:
    roles = ("user", "assistant")
    return [{"role": roles[n % 2], "text": f"{n} {text}"} for n in range(count)]


def _left_out(turns, budget: int) -> int:
    return history_left_out(turns, _history_messages(turns, budget_tokens=budget))


def test_a_conversation_that_fits_leaves_nothing_out():
    # Arrange
    turns = _turns(6)
    # Act
    left_out = _left_out(turns, 100_000)
    # Assert
    assert left_out == 0


def test_every_turn_is_either_sent_or_counted():
    # Arrange
    turns = _turns(20)
    sent = _history_messages(turns, budget_tokens=600)
    # Act
    left_out = history_left_out(turns, sent)
    # Assert
    assert 0 < left_out == len(turns) - len(sent)


def test_our_note_after_an_unanswered_question_is_not_counted_as_a_turn():
    # Arrange: two questions without an answer, everything fits.
    turns = [{"role": "user", "text": "first"}, {"role": "user", "text": "second"}]
    # Act
    left_out = _left_out(turns, 100_000)
    # Assert
    assert left_out == 0


def test_a_saved_answer_keeps_the_number():
    # Arrange
    usage = {**_event(), "history_left_out": 14}
    # Act
    saved = clean_context_usage(usage)
    # Assert
    assert saved["history_left_out"] == 14


@pytest.mark.django_db(transaction=True)
def test_a_real_turn_reports_what_did_not_fit(settings, default_destination):
    # Arrange: this AI's history budget holds a few turns.
    settings.SCITEX_HUB_MANAGED_ASSISTANT_ENABLED = True
    settings.SCITEX_HUB_ASSISTANT_HISTORY_TOKENS = 600
    # Act: every turn was exchanged with the AI that is asked now.
    with _GroqLike([{"content": "Three."}]) as provider:
        default_destination(provider.base)
        ai = destinations.configured_default().id
        turns = [{**turn, "destination_id": ai} for turn in _turns(20)]
        events = _pane_events(
            provider.base, default_destination, "left-out", history=turns
        )
    # Assert
    assert _usage(events)[-1].get("history_left_out", 0) > 0
