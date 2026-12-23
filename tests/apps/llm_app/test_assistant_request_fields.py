"""What the pane sends an AI beside the messages is fixed (SERI trial, 2026-12-23).

A model server writes request SETTINGS into its log in clear text, but no
question, answer or argument. vLLM also writes every tool definition there as
soon as a tool has ``strict: true`` or the request ``parallel_tool_calls:
false``. The computing side was told that neither is sent, so a new field here
is a decision to make with it first, not a detail of the code.
"""

import pytest
from django.test import Client, override_settings

from tests.apps.llm_app.limited_answers import LimitedProvider
from tests.apps.llm_app.test_assistant_app_operations import (
    GENERATE,
    _call,
    _send,
    _user_project,
)

#: Every field a request may carry.
FIELDS = {
    "model",
    "messages",
    "max_tokens",
    "temperature",
    "stream",
    "tools",
    "tool_choice",
    # Our own models only, {"include_usage": true}: the server's own count of the
    # tokens at the end of a stream. A setting, no content.
    "stream_options",
}


@pytest.fixture(params=[False, True], ids=["others", "our own"])
def requests_of_a_turn(request, db, demo_app, default_destination):
    """The bodies one turn with a tool call really sent."""
    user, _project, _root = _user_project(demo_app, "fields")
    replies = [
        {"content": None, "tool_calls": [_call("c1", GENERATE, {"title": "CPI"})]},
        {"content": "Done."},
    ]
    with (
        LimitedProvider(replies) as provider,
        override_settings(SCITEX_HUB_ASSISTANT_DEFAULT_SELF_HOSTED=request.param),
    ):
        default_destination(provider.base)
        client = Client()
        client.force_login(user)
        _send(client, "plot CPI", "fields/survey")
    return provider.requests


@pytest.mark.django_db(transaction=True)
def test_a_request_carries_only_the_agreed_fields(requests_of_a_turn):
    # Arrange
    sent = requests_of_a_turn
    # Act
    others = {field for body in sent for field in body} - FIELDS
    # Assert
    assert others == set()


@pytest.mark.django_db(transaction=True)
def test_the_model_chooses_its_tools_freely(requests_of_a_turn):
    # Arrange
    sent = requests_of_a_turn
    # Act
    choices = {body["tool_choice"] for body in sent if "tools" in body}
    # Assert
    assert choices == {"auto"}


@pytest.mark.django_db(transaction=True)
def test_a_tool_is_a_name_a_description_and_parameters(requests_of_a_turn):
    # Arrange
    tools = [tool for body in requests_of_a_turn for tool in body.get("tools", [])]
    # Act
    shapes = {(tuple(sorted(t)), tuple(sorted(t["function"]))) for t in tools}
    # Assert: no ``strict``
    assert shapes == {(("function", "type"), ("description", "name", "parameters"))}


@pytest.mark.django_db(transaction=True)
def test_a_stream_is_asked_for_its_count_and_nothing_else(requests_of_a_turn):
    # Arrange
    streamed = [body for body in requests_of_a_turn if body.get("stream")]
    # Act
    asked = [body["stream_options"] for body in streamed]
    # Assert
    assert asked == [{"include_usage": True}] * len(streamed)
