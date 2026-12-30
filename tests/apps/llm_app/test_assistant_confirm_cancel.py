"""The confirm card's Cancel declines the stored call; nothing runs.

Dev 2026-12-22: the card shown before a confirmed action (a SERI set-grade)
had only 「実行」; the only way out was to leave it. Cancel answers the same
stored call Confirm answers (``AssistantStep``, ``needs_confirmation``): it is
marked ``declined``, so neither a later Confirm nor a reload's card runs it.

Real pieces as in test_assistant_app_operations.py: the demo plugin, real
users and projects, the Hub's URLconf and a local OpenAI-compatible server.
"""

import json
import re
import uuid

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.utils import translation

from apps.infra.llm_app.models import AssistantStep
from tests.apps.llm_app.test_assistant_app_operations import (
    PACKAGE,
    _call,
    _send,
    _user_project,
)
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import _Provider

PUBLISH = "assistant_demo_reports_publish"
ENABLED = (f"{PACKAGE}.figures.generate", f"{PACKAGE}.reports.publish")


#: The Hub operation the pane's Cancel calls (hub_api/_assistant_confirmations).
DECLINE = "/api/v1/hub/assistant-confirmations/cancel"


def _decline(client, token):
    return client.post(
        DECLINE,
        {"token": token},
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
    )


@pytest.mark.django_db(transaction=True)
@pytest.mark.guards(
    defect="dev 2026-12-22: the confirm card had no Cancel; the only way out "
    "was to leave it"
)
def test_cancel_declines_the_call_so_nothing_runs_even_when_confirmed_later(
    demo_app, default_destination, compiled_catalogs
):
    # Arrange: publish waits for the user's answer on its card.
    user, _project, _root = _user_project(demo_app, "cancel-owner")
    replies = [
        {"content": None, "tool_calls": [_call("p1", PUBLISH, {})]},
        {"content": "ボタンで確認してください。"},
        {"content": "公開はしていません。"},
    ]
    page = f"/apps/{PACKAGE}/?project=cancel-owner/survey"
    with (
        _Provider(replies) as provider,
        override_settings(SCITEX_API_ENABLED_OPERATIONS=ENABLED),
        translation.override("en"),
    ):
        default_destination(provider.base)
        client = Client()
        client.force_login(user)
        client.cookies["django_language"] = "ja"
        first = _send(client, "レポートを公開して", "cancel-owner/survey")
        (card,) = [e for e in first if e["type"] == "confirm"]

        # Act: Cancel, then the old token is sent as if Confirm were pressed.
        cancelled = _decline(client, card["token"])
        reloaded = client.get("/chat/", {"embed": "1", "ctx_path": page})
        later = _send(
            client,
            "実行する：公開",
            "cancel-owner/survey",
            confirm_token=card["token"],
        )
        again = _decline(client, card["token"])

    # Assert: declined and recorded; no action ran; a reload draws no card.
    found = re.search(
        r"data-ai-pending-confirmations>(.*?)</script>",
        reloaded.content.decode(),
        re.S,
    )
    statuses = sorted(
        AssistantStep.objects.filter(user=user, kind="action").values_list(
            "status", flat=True
        )
    )
    assert (
        card["cancel"],
        cancelled.status_code,
        cancelled.json()["data"],
        statuses,
        json.loads(found.group(1)) if found else None,
        [e["status"] for e in later if e["type"] == "tool_end"],
        again.status_code,
        again.json()["code"],
        again.json()["detail"],
    ) == (
        "キャンセル",
        200,
        {"declined": True, "text": "キャンセルしました。何も実行していません。"},
        ["declined"],
        [],
        [],
        409,
        "hub.confirmation_not_waiting",
        "この操作はもう確認待ちではないため、キャンセルしていません。",
    )


@pytest.mark.django_db
def test_cancel_declines_only_the_asking_users_own_call():
    # Arrange: a call waiting on another user's card.
    owner = User.objects.create_user("cancel-a")
    other = User.objects.create_user("cancel-b")
    token = "k" * 32
    AssistantStep.objects.create(
        user=owner,
        turn_id=uuid.uuid4(),
        kind="action",
        name=PUBLISH,
        status="needs_confirmation",
        confirm_token=token,
    )
    client = Client()
    client.force_login(other)

    # Act
    with translation.override("en"):
        response = _decline(client, token)
        malformed = _decline(client, "short")

    # Assert
    assert (
        response.status_code,
        response.json()["detail"],
        malformed.status_code,
        AssistantStep.objects.get(confirm_token=token).status,
    ) == (
        409,
        "This step no longer waits for your answer, so nothing was cancelled.",
        409,
        "needs_confirmation",
    )
