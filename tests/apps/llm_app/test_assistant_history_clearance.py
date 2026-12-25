"""An AI gets no message exchanged with an AI that may receive more than it."""

import pytest

from apps.infra.llm_app.assistant import destinations
from apps.infra.llm_app.assistant.history_clearance import (
    allowed_history,
    clearance_of,
)


class _Address:
    """Stands for a destination's address: it knows its own id."""

    def __init__(self, own):
        self.own = own

    def matches(self, destination_id):
        return destination_id == self.own


def _entry(own, clearance):
    return destinations.AssistantDestination(
        label=own, destination=_Address(own), api_key_env="", clearance=clearance
    )


INSIDE = _entry("inside", "confidential")
TEAM = _entry("team", "internal")
OUTSIDE = _entry("outside", "public")
ALL = [INSIDE, TEAM, OUTSIDE]
#: A second outside AI.
OTHER = _entry("other", "public")


def _said(*writers):
    return [
        {
            "role": "user",
            "text": f"from {writer}",
            "destination_id": writer,
            "clearance": clearance_of(writer, ALL),
        }
        for writer in writers
    ]


@pytest.mark.parametrize(
    "entry, kept",
    [
        (INSIDE, ["inside", "team", "outside"]),
        (TEAM, ["team", "outside"]),
        (OUTSIDE, ["outside"]),
    ],
)
def test_an_ai_gets_what_was_said_to_one_cleared_for_no_more(entry, kept):
    # Arrange
    history = _said("inside", "team", "outside")
    # Act
    allowed, _ = allowed_history(history, entry, ALL)
    # Assert
    assert [item["destination_id"] for item in allowed] == kept


@pytest.mark.parametrize(
    "now, kept", [(INSIDE, ["1", "2", "3"]), (OUTSIDE, ["2"])]
)
def test_going_back_and_forth_does_not_carry_the_inside_part_out(now, kept):
    # Arrange: inside, then outside, then inside again.
    writers = {"1": "inside", "2": "outside", "3": "inside"}
    history = [
        {**_said(writer)[0], "text": text} for text, writer in writers.items()
    ]
    # Act
    allowed, _ = allowed_history(history, now, ALL)
    # Assert
    assert [item["text"] for item in allowed] == kept


@pytest.mark.parametrize("writer", [None, "", 5, "no-longer-offered"])
def test_an_unknown_writer_counts_as_the_highest(writer):
    # Arrange
    entries = ALL
    # Act
    clearance = clearance_of(writer, entries)
    # Assert
    assert clearance == "confidential"


@pytest.mark.parametrize("entry, withheld", [(OUTSIDE, True), (INSIDE, False)])
def test_it_says_whether_something_was_left_out(entry, withheld):
    # Arrange
    history = _said("inside")
    # Act
    _, left_out = allowed_history(history, entry, ALL)
    # Assert
    assert left_out is withheld


@pytest.mark.parametrize(
    "then, now, kept",
    [
        (None, OTHER, 0),  # from before the rule: it may repeat an inside answer
        ("internal", OTHER, 0),  # the outside AI was cleared for more then
        ("public", OTHER, 1),
        (None, OUTSIDE, 1),  # the very AI it was exchanged with
        (None, INSIDE, 1),
    ],
)
def test_the_clearance_at_the_time_counts_too(then, now, kept):
    # Arrange
    message = {"role": "assistant", "text": "a", "destination_id": "outside"}
    if then:
        message["clearance"] = then
    # Act
    allowed, _ = allowed_history([message], now, [*ALL, OTHER])
    # Assert
    assert len(allowed) == kept


def test_a_message_without_a_writer_does_not_reach_an_outside_ai():
    # Arrange
    history = [{"role": "assistant", "text": "an old page sent this"}]
    # Act
    allowed, _ = allowed_history(history, OUTSIDE, ALL)
    # Assert
    assert allowed == []


@pytest.mark.parametrize("raw", [None, "text", {}])
def test_what_is_no_list_is_passed_as_it_is(raw):
    # Arrange
    entry = OUTSIDE
    # Act
    allowed, _ = allowed_history(raw, entry, ALL)
    # Assert
    assert allowed == raw


@pytest.mark.parametrize(
    "stated, goes",
    [("confidential", False), ("internal", False), ("public", True), ("", True)],
)
def test_a_free_or_own_key_ai_gets_nothing_exchanged_with_a_higher_one(stated, goes):
    # Arrange: such an AI has no entry; its own messages state no clearance
    said = [{"role": "assistant", "text": "answer", "clearance": stated}]
    # Act
    kept, left_out = allowed_history(said, None, [])
    # Assert
    assert (bool(kept), left_out) == (goes, not goes)


def test_a_level_nobody_knows_counts_as_the_highest_for_them():
    # Arrange
    said = [{"role": "assistant", "text": "answer", "clearance": "made-up"}]
    # Act
    kept, _left_out = allowed_history(said, None, [])
    # Assert
    assert kept == []
