"""The AI pane deletes a file and resets the project — after the user confirms.

Both are the Hub's own ``hub`` operations (``hub_files_delete``,
``hub_projects_reset``), offered on any page with a selected project; the
reset only while ``SCITEX_HUB_PROJECT_RESET_ENABLED`` is on. Real pieces only:
the Hub's URLconf through Django's test client, a real Git repository, and a
local OpenAI-compatible server standing in for the AI provider.
"""

import json

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.urls import reverse

from apps.infra.project_app.models import Project
from tests.apps.hub_api.test_project_reset import (
    INITIAL_FILES,
    commit_count,
    git,
    make_worked_on_project,
)
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import (
    _Provider,
    _stream,
)

RESET = "hub_projects_reset"
DELETE = "hub_files_delete"
# The pane offers the rest of the Hub dock too (hub_operations.py,
# ADR-0005); these tests are about the project's own two operations.
PROJECT_OWN = frozenset({DELETE, RESET})


@pytest.fixture
def pane(tmp_path):
    with override_settings(
        BASE_DIR=tmp_path,
        SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
        SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS=True,
        SCITEX_HUB_ASSISTANT_ACTION_MODULES=(),
        SCITEX_HUB_CHAT_PROJECT_API_PACKAGES=(),
        SCITEX_HUB_PROJECT_RESET_ENABLED=True,
    ):
        yield tmp_path


def _owner_project(base, username):
    user = User.objects.create_user(username)
    Project.objects.create(name="lab", slug="lab", owner=user)
    root = base / "data" / "users" / username / "proj" / "lab"
    make_worked_on_project(root)
    return user, root


def _call(call_id, name, arguments):
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


def _send(client, prompt, project_ref, **extra):
    destination = client.get(reverse("llm_app:api_current_model")).json()["destination"]
    return _stream(
        client.post(
            reverse("llm_app:api_chat_stream"),
            {
                "prompt": prompt,
                "destination_id": destination["id"],
                "context": {"page": f"/{project_ref}/", "project_slug": project_ref},
                **extra,
            },
            content_type="application/json",
        )
    )


@pytest.mark.django_db(transaction=True)
def test_the_pane_resets_the_project_only_after_the_user_confirms(
    pane, default_destination
):
    # Arrange
    user, root = _owner_project(pane, "pane-reset")
    before = commit_count(root)
    replies = [
        {"content": None, "tool_calls": [_call("r1", RESET, {})]},
        {"content": "Please confirm the reset in the pane."},
        {"content": "The project is back to its initial state."},
    ]
    with _Provider(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        asked = _send(client, "初期状態に戻して", "pane-reset/lab")
        kept = (root / "notes.txt").exists()
        (confirm,) = [e for e in asked if e["type"] == "confirm"]
        confirmed = _send(
            client, "Confirm", "pane-reset/lab", confirm_token=confirm["token"]
        )

    # Assert
    tools = {t["function"]["name"] for t in provider.requests[0]["body"]["tools"]}
    assert (
        sorted(tools & PROJECT_OWN),
        kept,
        [(e["type"], e.get("status")) for e in confirmed if e["type"] == "tool_end"],
        commit_count(root),
        sorted(git(root, "ls-files").split()),
        (root / "notes.txt").exists(),
    ) == (
        [DELETE, RESET],
        True,
        [("tool_end", "ok")],
        before + 1,
        INITIAL_FILES,
        False,
    )


@pytest.mark.django_db(transaction=True)
def test_the_pane_deletes_a_file_after_the_user_confirms(pane, default_destination):
    # Arrange
    user, root = _owner_project(pane, "pane-delete")
    replies = [
        {
            "content": None,
            "tool_calls": [_call("d1", DELETE, {"file_id": "notes.txt"})],
        },
        {"content": "Please confirm."},
        {"content": "Deleted."},
    ]
    with _Provider(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        asked = _send(client, "delete notes.txt", "pane-delete/lab")
        kept = (root / "notes.txt").exists()
        (confirm,) = [e for e in asked if e["type"] == "confirm"]
        _send(client, "Confirm", "pane-delete/lab", confirm_token=confirm["token"])

    # Assert
    assert (kept, confirm["arguments"], (root / "notes.txt").exists()) == (
        True,
        {"file_id": "notes.txt"},
        False,
    )


@pytest.mark.django_db(transaction=True)
def test_with_the_switch_off_the_pane_offers_no_reset(pane, default_destination):
    # Arrange
    user, _root = _owner_project(pane, "pane-off")
    with _Provider([{"content": "Hello."}]) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        with override_settings(SCITEX_HUB_PROJECT_RESET_ENABLED=False):
            _send(client, "hi", "pane-off/lab")

    # Assert
    tools = {t["function"]["name"] for t in provider.requests[0]["body"]["tools"]}
    assert sorted(tools & PROJECT_OWN) == [DELETE]
