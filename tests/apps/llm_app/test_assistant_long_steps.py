"""A long app step is waited for as long as it declares, and never called failed.

Measured on dev 2026-12-21: SERI's extract took 120.8 s and finished ok, but
the pane had stopped at 120 s and said "timed out", so the model ran it again.

Real pieces only: real actions that sleep (assistant_slow_test_actions.py),
the Hub's chat endpoint through Django's test client, real scitex-sdk
``ApiOperation``s, and a local OpenAI-compatible server for the AI provider.
"""

import json
import time

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.urls import reverse
from scitex_sdk.app.api_ops import ApiOperation

from apps.infra.llm_app.assistant.actions import ActionResult, AssistantAction
from apps.infra.llm_app.assistant.app_operations import operation_timeout
from apps.infra.llm_app.assistant.step_runner import step_limit
from apps.infra.llm_app.models import AssistantStep
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import (
    _Provider,
    _stream,
)

SLOW_ACTIONS = ("tests.apps.llm_app.assistant_slow_test_actions",)


def _action(timeout_seconds=None) -> AssistantAction:
    return AssistantAction(
        name="long",
        app="Test",
        title="Long",
        description="",
        run=lambda ctx, args: ActionResult({"ok": True}),
        timeout_seconds=timeout_seconds,
    )


@override_settings(
    SCITEX_HUB_ASSISTANT_STEP_TIMEOUT_SECONDS=120,
    SCITEX_HUB_ASSISTANT_STEP_MAX_TIMEOUT_SECONDS=600,
)
@pytest.mark.parametrize(
    "declared, waited",
    [(None, 120), (300, 300), (60, 120), (10_000, 600)],
)
def test_a_declared_wait_extends_the_step_limit_up_to_the_hubs_cap(declared, waited):
    # Act
    limit = step_limit(_action(declared))

    # Assert
    assert limit == waited


@pytest.mark.parametrize(
    "cost, declared", [("light", None), ("standard", 300), ("heavy", 600)]
)
def test_an_operations_compute_cost_declares_its_wait(cost, declared):
    # Arrange
    op = ApiOperation(
        package="demo",
        resource="sources",
        verb="extract",
        handler="demo.api:extract",
        item=False,
        project_scoped=True,
        compute_cost=cost,
    )

    # Act
    seconds = operation_timeout(op)

    # Assert
    assert seconds == declared


def _turn(default_destination, name: str, username: str, language: str = "en"):
    """One pane turn whose model calls the action ``name`` once."""
    call = {
        "id": "c1",
        "type": "function",
        "function": {"name": name, "arguments": "{}"},
    }
    replies = [{"content": None, "tool_calls": [call]}, {"content": "Noted."}]
    with _Provider(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.cookies["django_language"] = language
        user = User.objects.create_user(username)
        client.force_login(user)
        destination = client.get(reverse("llm_app:api_current_model")).json()[
            "destination"
        ]
        events = _stream(
            client.post(
                reverse("llm_app:api_chat_stream"),
                {"prompt": "run it", "destination_id": destination["id"]},
                content_type="application/json",
            )
        )
    messages = provider.requests[1]["body"]["messages"]
    tool_reply = json.loads([m for m in messages if m["role"] == "tool"][-1]["content"])
    end = next(e for e in events if e["type"] == "tool_end")
    return user, end, tool_reply


def _action_steps(user) -> list[tuple[str, str]]:
    rows = AssistantStep.objects.filter(user=user, kind="action")
    return list(rows.values_list("name", "status"))


@pytest.mark.django_db(transaction=True)
@override_settings(
    SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
    SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS=True,
    SCITEX_HUB_ASSISTANT_ACTION_MODULES=SLOW_ACTIONS,
    SCITEX_HUB_ASSISTANT_STEP_TIMEOUT_SECONDS=1,
)
def test_a_step_that_declares_a_longer_wait_is_not_cut_at_the_step_limit(
    default_destination,
):
    # Arrange: the step takes 1.5 s; the Hub's limit is 1 s; it declares 3 s.
    # Act
    user, end, tool_reply = _turn(
        default_destination, "test_slow_declared", "long-step-declared"
    )

    # Assert
    assert (end["status"], tool_reply, _action_steps(user)) == (
        "ok",
        {"ok": True, "made": "the result"},
        [("test_slow_declared", "ok")],
    )


@pytest.mark.django_db(transaction=True)
@override_settings(
    SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
    SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS=True,
    SCITEX_HUB_ASSISTANT_ACTION_MODULES=SLOW_ACTIONS,
    SCITEX_HUB_ASSISTANT_STEP_TIMEOUT_SECONDS=1,
)
def test_a_step_past_its_wait_is_still_running_not_failed_and_logs_its_end(
    default_destination, compiled_catalogs
):
    # Arrange: the step takes 1.5 s and declares nothing; the limit is 1 s.
    # Act
    user, end, tool_reply = _turn(
        default_destination, "test_slow", "long-step-running", language="ja"
    )
    deadline = time.monotonic() + 10
    while _action_steps(user) != [("test_slow", "ok")] and time.monotonic() < deadline:
        time.sleep(0.1)

    # Assert: the pane and the model hear "still working", never "failed";
    # the step logged ``running`` gets its real outcome once the worker ends.
    assert (
        end["status"],
        end["note"],
        tool_reply["running"],
        "error" in tool_reply,
        "Do not run it again" in tool_reply["message"],
        _action_steps(user),
    ) == (
        "running",
        "まだ処理中です（1 秒経過）。終わったら結果を表示します。",
        True,
        False,
        True,
        [("test_slow", "ok")],
    )
