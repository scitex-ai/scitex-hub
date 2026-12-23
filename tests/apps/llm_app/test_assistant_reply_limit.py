"""The output limit belongs to the model: ours may think, paid ones stay small.

The model's thinking counts as output; 2048 tokens cut off 22 % of short office
questions on our own model (2026-12-23). A local HTTP server stands in for it.
"""

import pytest
from django.test import override_settings

from apps.infra.llm_app.assistant import transport
from apps.infra.llm_app.assistant.destinations import _entry, configured_default
from apps.infra.llm_app.assistant.reply_limit import answer_seconds, reply_limit
from apps.infra.llm_app.views.chat_prompt import _history_messages
from tests.apps.llm_app.limited_answers import LimitedProvider

QUESTION = [{"role": "user", "content": "短い質問"}]
ANSWER = {"content": "答え"}
#: vLLM's own words.
TOO_LONG = {
    "error": (
        400,
        "'max_tokens' or 'max_completion_tokens' is too large: 8192. This model's "
        "maximum context length is 131072 tokens and your request has 125000 input "
        "tokens (8192 > 131072 - 125000).",
    )
}
OTHER = {"error": (400, "bad request")}


def _destination(base="http://127.0.0.1:9/v1", **own):
    return _entry({"provider": "P", "model": "m", "api_base": base, **own})


def _sent(replies, *, streamed=False, messages=QUESTION, **own):
    """The limits the server was sent for one answer of such a destination."""
    with LimitedProvider(replies) as provider:
        entry = _destination(provider.base, **own)
        limit = reply_limit(entry, streamed=streamed)
        if streamed:
            list(transport.stream(entry, messages, max_tokens=limit))
        else:
            transport.complete(entry, messages, max_tokens=limit)
    return [request["max_tokens"] for request in provider.requests]


@pytest.mark.parametrize(
    "own, streamed, limit",
    [
        ({}, False, 1000),
        ({}, True, 2048),
        ({"context_tokens": 131072}, False, 1000),
        ({"self_hosted": True}, False, 8192),
        ({"self_hosted": True}, True, 8192),
        ({"self_hosted": True, "reply_tokens": 12000}, False, 12000),
        ({"reply_tokens": 1500}, True, 1500),
        ({"self_hosted": "yes"}, False, 1000),
    ],
)
def test_each_kind_of_model_is_sent_its_limit(own, streamed, limit):
    # Arrange
    # Act
    sent = _sent([ANSWER], streamed=streamed, **own)
    # Assert
    assert sent == [limit]


def test_the_setting_moves_our_own_models_only():
    # Arrange
    ours, paid = _destination(self_hosted=True), _destination()
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_SELF_HOSTED_REPLY_TOKENS=16384):
        limits = reply_limit(ours), reply_limit(paid)
    # Assert
    assert limits == (16384, 1000)


@pytest.mark.parametrize("ours, limit", [(True, 8192), (False, 1000)])
def test_the_default_destination_is_ours_when_the_host_says_so(
    default_destination, ours, limit
):
    # Arrange
    default_destination("http://127.0.0.1:9/v1")
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_DEFAULT_SELF_HOSTED=ours):
        entry = configured_default()
    # Assert
    assert reply_limit(entry) == limit


@pytest.mark.parametrize("streamed, small", [(False, 1000), (True, 2048)])
def test_a_long_request_leaves_a_smaller_reply(streamed, small):
    # Arrange: about 25 000 of 32 768 tokens, on the high side.
    messages = [{"role": "user", "content": "word" * 20_000}]
    # Act
    (limit,) = _sent(
        [ANSWER],
        streamed=streamed,
        messages=messages,
        self_hosted=True,
        context_tokens=32768,
    )
    # Assert
    assert small < limit < 8192


@pytest.mark.parametrize("streamed, small", [(False, 1000), (True, 2048)])
def test_a_reply_that_does_not_fit_is_asked_for_smaller(streamed, small):
    # Arrange
    # Act
    sent = _sent([TOO_LONG, ANSWER], streamed=streamed, self_hosted=True)
    # Assert
    assert sent == [8192, small]


def test_a_request_too_long_for_the_small_limit_too_is_the_error():
    # Arrange
    # Act
    # Assert
    with pytest.raises(transport.TransportError):
        _sent([TOO_LONG, TOO_LONG, ANSWER], self_hosted=True)


@pytest.mark.parametrize("own, reply", [({}, TOO_LONG), ({"self_hosted": True}, OTHER)])
def test_nothing_else_is_asked_for_again(own, reply):
    # Arrange
    # Act
    # Assert
    with pytest.raises(transport.TransportError):
        _sent([reply, ANSWER], **own)


def test_a_longer_reply_of_our_own_model_is_waited_for():
    # Arrange: it is not streamed, so nothing comes before all of it is written.
    ours, paid = _destination(self_hosted=True), _destination()
    # Act
    seconds = [answer_seconds(entry, reply_limit(entry)) for entry in (ours, paid)]
    # Assert
    assert (seconds[0] > 300, seconds[1]) == (True, 60)


@pytest.mark.parametrize("budget, each", [(None, 1500), (100_000, 8000)])
def test_the_newest_answer_keeps_its_end_to_go_on_from(budget, each):
    # Arrange
    history = [
        {"role": "user", "text": "q"},
        {"role": "assistant", "text": f"A{'x' * 20_000}Z"},
    ]
    # Act
    sent = _history_messages(history, budget_tokens=budget)[1]["content"]
    # Assert
    assert (sent[0], sent[-1], len(sent) <= each) == ("A", "Z", True)


# EOF
