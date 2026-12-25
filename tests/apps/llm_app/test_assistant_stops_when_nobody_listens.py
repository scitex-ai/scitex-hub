"""A reader who leaves ends the turn: the provider is not asked again for them."""

import asyncio

import pytest

from apps.infra.llm_app.assistant.destinations import _entry
from apps.infra.llm_app.assistant.turn_rounds import _round, _streamed
from apps.infra.llm_app.views.sse_utils import with_keepalive
from tests.apps.llm_app.test_assistant_tool_turns import _GroqLike

QUESTION = [{"role": "user", "content": "hi"}]
#: "Wait half a second", then an answer nobody would read.
BUSY = [
    {
        "status": 429,
        "headers": {"retry-after": "0.5"},
        "body": {"error": {"message": "Rate limit reached. Please try again."}},
    },
    {"content": "too late"},
]


def _requests_after_leaving(events_of):
    """How often the provider is asked when the reader leaves during the wait."""

    async def read_and_leave(entry):
        events = events_of(entry)
        first = await anext(events)
        await events.aclose()
        await asyncio.sleep(1.2)
        return first["type"]

    with _GroqLike(BUSY) as provider:
        entry = _entry(
            {
                "label": "Test",
                "provider": "Groq",
                "model": "m",
                "api_base": provider.base,
            }
        )
        first = asyncio.run(read_and_leave(entry))
        return first, len(provider.requests)


@pytest.mark.parametrize(
    "events_of",
    [
        lambda entry: _streamed(entry, QUESTION),
        lambda entry: _round(entry, QUESTION, None, "en"),
    ],
    ids=["plain answer", "round with tools"],
)
def test_the_provider_is_not_asked_again_after_the_reader_left(events_of):
    # Arrange
    turn = events_of
    # Act
    outcome = _requests_after_leaving(turn)
    # Assert
    assert outcome == ("waiting", 1)


def test_leaving_between_two_events_closes_the_turn_at_once():
    # Arrange
    closed = []

    async def turn():
        try:
            yield {"type": "chunk", "text": "first"}
            yield {"type": "chunk", "text": "second"}
        finally:
            closed.append(True)

    async def read_and_leave():
        inner = turn()  # kept alive: closing must not wait for its collection
        stream = with_keepalive(inner)
        await anext(stream)
        await stream.aclose()
        return list(closed)

    # Act
    seen = asyncio.run(read_and_leave())
    # Assert
    assert seen == [True]
