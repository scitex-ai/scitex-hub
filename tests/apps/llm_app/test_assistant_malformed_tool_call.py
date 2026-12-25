"""A tool call the provider cannot parse is asked for once more.

Dev, 2026-12-22: "a smooth sine curve" ended with "The AI service could not
answer": Groq answered 400 ``tool_use_failed`` ("Failed to parse tool call
arguments as JSON"). A local HTTP server stands in for the provider.
"""

import pytest

from apps.infra.llm_app.assistant import transport
from apps.infra.llm_app.assistant.destinations import _entry
from tests.apps.llm_app.test_assistant_tool_turns import _GroqLike, _rate_limited

MALFORMED = {
    "status": 400,
    "body": {
        "error": {
            "message": "Failed to parse tool call arguments as JSON",
            "type": "invalid_request_error",
            "code": "tool_use_failed",
        }
    },
}
REFUSED = {
    "status": 400,
    "body": {"error": {"message": "bad request", "code": "invalid_request_error"}},
}
QUESTION = [{"role": "user", "content": "Draw a smooth sine curve."}]
TOOLS = [{"type": "function", "function": {"name": "plot", "parameters": {}}}]


def _complete(provider):
    entry = _entry(
        {"label": "Test", "provider": "Groq", "model": "m", "api_base": provider.base}
    )
    return transport.complete(entry, QUESTION, tools=TOOLS)


def test_a_malformed_tool_call_is_asked_for_again():
    # Arrange
    with _GroqLike([MALFORMED, {"content": "Done."}]) as provider:
        # Act
        message = _complete(provider)
    # Assert
    assert message["content"] == "Done."


def test_the_second_request_tells_the_model_what_went_wrong():
    # Arrange
    with _GroqLike([MALFORMED, {"content": "Done."}]) as provider:
        # Act
        _complete(provider)
    # Assert
    assert provider.requests[1]["messages"] == [
        *QUESTION,
        transport.MALFORMED_CALL_NOTE,
    ]


def test_a_second_malformed_call_is_the_error():
    # Arrange
    with _GroqLike([MALFORMED, MALFORMED, {"content": "no"}]) as provider:
        # Act
        with pytest.raises(transport.TransportError):
            _complete(provider)
    # Assert
    assert len(provider.requests) == 2


def test_another_refusal_is_not_repeated():
    # Arrange
    with _GroqLike([REFUSED, {"content": "no"}]) as provider:
        # Act
        with pytest.raises(transport.TransportError):
            _complete(provider)
    # Assert
    assert len(provider.requests) == 1


def test_a_rate_limit_after_the_repeat_is_still_waited_out():
    # Arrange
    replies = [MALFORMED, _rate_limited(6000), {"content": "Done."}]
    with _GroqLike(replies) as provider:
        # Act
        message = _complete(provider)
    # Assert
    assert message["content"] == "Done."


def test_the_callers_messages_are_not_changed():
    # Arrange
    before = list(QUESTION)
    with _GroqLike([MALFORMED, {"content": "Done."}]) as provider:
        # Act
        _complete(provider)
    # Assert
    assert QUESTION == before


# EOF
