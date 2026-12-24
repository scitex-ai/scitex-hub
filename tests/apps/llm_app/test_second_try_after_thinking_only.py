"""An answer of thinking only is asked for once more: our own model, once per turn.

Real pieces, as in test_answers_that_end_at_the_limit.py: the view, the turn and a
local HTTP server standing in for the AI provider.
"""

import logging

import pytest
from django.test import override_settings

from tests.apps.llm_app.limited_answers import cut_call
from tests.apps.llm_app.test_answers_that_end_at_the_limit import (
    HALF,
    THINKING,
    _ask,
    _said,
    _text,
)
from tests.apps.llm_app.test_assistant_app_operations import GENERATE, _user_project
from tests.apps.llm_app.test_assistant_app_places import answers_app  # noqa: F401

pytestmark = pytest.mark.django_db(transaction=True)

ANSWER = {"content": "前の月より下がりました。"}
NOTICE = "AI が答えにたどり着きませんでした。もう一度試しています…"
STEP = {"tool_calls": [cut_call(GENERATE, '{"title": "CPI"}')]}


@pytest.fixture(params=[True, False], ids=["tools", "no tools"])
def own(request, demo_app, default_destination, compiled_catalogs):
    """The pane on a model of our own, with and without tools."""
    user, *_ = _user_project(demo_app, "again")
    with override_settings(
        SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS=request.param,
        SCITEX_HUB_ASSISTANT_DEFAULT_SELF_HOSTED=True,
    ):
        yield lambda replies: _ask(user, replies, service=default_destination)


def test_the_second_answer_is_the_answer(own):
    # Arrange
    # Act
    events, _provider = own([THINKING, ANSWER])
    # Assert
    assert (_text(events), _said(events)) == (ANSWER["content"], None)


def test_the_person_reads_that_it_is_tried_again(own):
    # Arrange
    # Act
    events, _provider = own([THINKING, ANSWER])
    # Assert
    assert NOTICE in [e.get("text") for e in events if e["type"] == "waiting"]


def test_the_notice_stands_until_the_answer_comes(own):
    # Arrange: the pane takes the line away at the next event of any kind.
    # Act
    events, _provider = own([THINKING, ANSWER])
    # Assert
    kinds = [e["type"] for e in events]
    before = kinds[: kinds.index("chunk")]
    assert before.count("waiting") >= 2 or before[-1] == "waiting"


def test_the_second_request_is_the_same_but_for_the_temperature(own):
    # Arrange
    # Act
    _events, provider = own([THINKING, ANSWER])
    # Assert
    first, second = provider.requests
    first.pop("temperature")
    assert first == second


def test_a_first_answer_that_can_be_read_is_not_asked_for_again(own):
    # Arrange
    # Act
    _events, provider = own([HALF, ANSWER])
    # Assert
    assert len(provider.requests) == 1


def test_how_the_second_try_ended_is_counted(own, caplog):
    # Arrange
    caplog.set_level(logging.INFO)
    # Act
    own([THINKING, ANSWER])
    # Assert
    assert "second try after thinking only: model=default-model answered=yes" in (
        caplog.text
    )


def test_it_is_not_tried_when_the_turn_has_too_little_time_left(own):
    # Arrange: the first try takes more than half of the turn.
    slow = {**THINKING, "stall": 2.5}
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_TURN_TIMEOUT_SECONDS=4):
        _events, provider = own([slow, ANSWER])
    # Assert
    assert len(provider.requests) == 1


def test_after_a_step_the_answer_is_asked_for_and_the_step_not_repeated(
    demo_app, default_destination, compiled_catalogs
):
    # Arrange
    user, *_ = _user_project(demo_app, "again")
    own = override_settings(SCITEX_HUB_ASSISTANT_DEFAULT_SELF_HOSTED=True)
    # Act
    with own:
        events, _provider = _ask(
            user, [STEP, THINKING, ANSWER], service=default_destination
        )
    # Assert
    steps = [e["status"] for e in events if e["type"] == "tool_end"]
    assert (steps, _text(events)) == (["ok"], ANSWER["content"])


def test_there_is_one_second_try_in_a_turn(
    demo_app, default_destination, compiled_catalogs
):
    # Arrange
    user, *_ = _user_project(demo_app, "again")
    replies = [THINKING, STEP, THINKING, ANSWER]
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_DEFAULT_SELF_HOSTED=True):
        _events, provider = _ask(user, replies, service=default_destination)
    # Assert
    assert len(provider.requests) == 3
