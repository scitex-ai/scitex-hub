"""The opt-in "chat only" switch of the Hub assistant.

Operator, 2026-12-18: the assistant has the user's full permissions by
default; narrowing them is an opt-in advanced setting. With chat only on, a
turn offers the model no tools, its system text says it cannot act, and a
tool call the model makes anyway runs nothing. Whatever the setting, the tool
loop runs only the tools it offered.

Real pieces, as in test_assistant_app_operations.py: a real plugin, real users
and project directories, the Hub's URLconf through Django's test client, and a
local OpenAI-compatible HTTP server standing in for the AI provider.
"""

import pytest
from django.contrib.auth.models import AnonymousUser, User
from django.test import Client
from django.urls import reverse

from apps.infra.accounts_app.models import UserProfile
from apps.infra.llm_app.assistant.chat_only import chat_only, offered_names, refusal
from apps.infra.llm_app.models import AssistantStep
from apps.infra.llm_app.page_context import NO_ACT_RULE
from tests.apps.llm_app.test_assistant_app_operations import (
    GENERATE,
    _call,
    _send,
    _user_project,
)
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import _Provider

TOOLS = [{"type": "function", "function": {"name": "files_read"}}]


def _choose_chat_only(user, on=True):
    UserProfile.objects.update_or_create(
        user=user, defaults={"assistant_chat_only": on}
    )


@pytest.mark.django_db
def test_a_new_user_is_not_chat_only():
    # Arrange
    user = User.objects.create_user("full-permissions")

    # Act
    result = chat_only(user)

    # Assert
    assert result is False


@pytest.mark.django_db
def test_a_user_who_chose_chat_only_is_chat_only():
    # Arrange
    user = User.objects.create_user("talks-only")
    _choose_chat_only(user)

    # Act
    result = chat_only(user)

    # Assert
    assert result is True


def test_an_anonymous_user_is_not_chat_only():
    # Arrange
    user = AnonymousUser()

    # Act
    result = chat_only(user)

    # Assert
    assert result is False


def test_an_offered_tool_is_not_refused():
    # Arrange
    offered = offered_names(TOOLS)

    # Act
    result = refusal("files_read", offered)

    # Assert
    assert result is None


def test_a_tool_that_was_not_offered_is_refused():
    # Arrange
    offered = offered_names(TOOLS)

    # Act
    result = refusal("files_delete", offered)

    # Assert
    assert "not available" in result


def test_with_no_tools_offered_every_call_is_refused():
    # Arrange
    offered = offered_names(None)

    # Act
    result = refusal("ui_action", offered)

    # Assert
    assert result is not None


@pytest.mark.django_db
def test_the_settings_page_saves_the_chat_only_switch():
    # Arrange
    user = User.objects.create_user("settings-owner")
    client = Client()
    client.force_login(user)

    # Act
    client.post(
        reverse("accounts_app:ai_providers"), {"action": "chat_only", "chat_only": "on"}
    )

    # Assert
    assert chat_only(user) is True


@pytest.mark.django_db
def test_the_settings_page_turns_chat_only_off_again():
    # Arrange
    user = User.objects.create_user("settings-undo")
    _choose_chat_only(user)
    client = Client()
    client.force_login(user)

    # Act: an unchecked box is not sent at all.
    client.post(reverse("accounts_app:ai_providers"), {"action": "chat_only"})

    # Assert
    assert chat_only(user) is False


@pytest.mark.django_db(transaction=True)
def test_a_chat_only_turn_offers_no_tools_and_runs_none(demo_app, default_destination):
    # Arrange: the model asks for a figure although it was offered no tools.
    user, _project, root = _user_project(demo_app, "chat-only-owner")
    _choose_chat_only(user)
    replies = [
        {"content": None, "tool_calls": [_call("c1", GENERATE, {"title": "CPI"})]},
        {"content": "I can only explain how to do that."},
    ]
    with _Provider(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        events = _send(client, "plot this month's CPI", "chat-only-owner/survey")

    # Assert
    first = provider.requests[0]["body"]
    system = next(m["content"] for m in first["messages"] if m["role"] == "system")
    assert (
        first.get("tools") or [],
        NO_ACT_RULE in system,
        (root / "figures" / "fig-1.txt").exists(),
        [e for e in events if e["type"] in ("tool_start", "confirm")],
        AssistantStep.objects.filter(user=user, kind="action").exists(),
    ) == ([], True, False, [], False)


@pytest.mark.django_db(transaction=True)
def test_with_chat_only_off_the_same_turn_still_acts(demo_app, default_destination):
    # Arrange: the default, full permissions.
    user, _project, root = _user_project(demo_app, "acting-owner")
    replies = [
        {"content": None, "tool_calls": [_call("c1", GENERATE, {"title": "CPI"})]},
        {"content": "Figure generated."},
    ]
    with _Provider(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        _send(client, "plot this month's CPI", "acting-owner/survey")

    # Assert
    assert (root / "figures" / "fig-1.txt").read_text() == "CPI"
