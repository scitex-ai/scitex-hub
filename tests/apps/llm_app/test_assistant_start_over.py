"""The AI pane may propose "Start over, keep my sources"; the person confirms it.

The Hub's URLconf through Django's test client, a real project and an installed
app that makes things, and a local OpenAI-compatible server as the AI provider.
"""

# ruff: noqa: F811 - pytest fixtures are named twice
from __future__ import annotations

import pytest
from django.test import override_settings

pytest.importorskip("scitex_sdk.made", reason="this SciTeX SDK has no `made` yet")

from tests.apps.hub_api.start_over_hub import (  # noqa: E402, F401
    HANDLE,
    client,
    hub,
    owner,
    project,
    root,
)
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import (  # noqa: E402
    _Provider,
)
from tests.apps.llm_app.test_assistant_project_operations import (  # noqa: E402
    _call,
    _send,
)

pytestmark = pytest.mark.django_db(transaction=True)

TOOL = "hub_projects_start_over"


@pytest.fixture
def pane(root):
    with override_settings(
        SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
        SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS=True,
        SCITEX_HUB_ASSISTANT_ACTION_MODULES=(),
        SCITEX_HUB_CHAT_PROJECT_API_PACKAGES=(),
    ):
        yield root


def _ask(client, default_destination, *, confirm: bool, language: str = "en"):
    """The pane's confirm card, and the events after the user's Confirm."""
    client.cookies["django_language"] = language
    replies = [
        {"content": None, "tool_calls": [_call("s1", TOOL, {})]},
        {"content": "Please confirm."},
        {"content": "Done."},
    ]
    with _Provider(replies) as provider:
        default_destination(provider.base)
        asked = _send(client, "start over", HANDLE)
        (card,) = [event for event in asked if event["type"] == "confirm"]
        if not confirm:
            return card, []
        return card, _send(client, "Confirm", HANDLE, confirm_token=card["token"])


@pytest.mark.parametrize(
    ("language", "goes", "stays"),
    [
        ("en", "Corrections made by hand go too.", "This stays:"),
        ("ja", "手で直した内容も一緒に取り除かれます。", "残るもの："),
    ],
)
def test_the_card_names_what_goes_and_what_stays_and_nothing_has_gone(
    pane, client, default_destination, language, goes, stays
):
    # Arrange
    report = pane / "report" / "index.html"
    # Act
    card, _events = _ask(client, default_destination, confirm=False, language=language)
    # Assert
    said = card["question"]
    assert (goes in said, stays in said, "Articles" in said, report.exists()) == (
        True,
        True,
        True,
        True,
    )


def test_after_the_users_confirm_the_made_things_are_gone(
    pane, client, default_destination
):
    # Arrange
    published = pane / ".scitex/maker/published/1/index.html"
    # Act
    _card, events = _ask(client, default_destination, confirm=True)
    # Assert
    ends = [event["status"] for event in events if event["type"] == "tool_end"]
    assert (ends, (pane / "report").exists(), published.exists()) == (
        ["ok"],
        False,
        True,
    )
