"""The assistant pane runs the current app's ``scitex.apis`` operations.

On an app page with a selected project, the app's project operations (as the
SDK admits and serves them at /api/v1/<package>/) are the model's tools; each
call runs that REST view as the signed-in user for the selected project, is
shown as a step, and is logged. A delete waits for the user's Confirm.

Real pieces only: a real plugin published under a temporary distribution's
entry point, real users and project directories, the Hub's URLconf through
Django's test client, and a local OpenAI-compatible HTTP server standing in
for the AI provider (as in test_assistant_pane_switch_and_actions.py).
"""

import importlib
import json
import sys
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.urls import reverse

from apps.infra.llm_app.models import AssistantStep
from apps.infra.project_app.models import Project
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import (
    _Provider,
    _stream,
)

PACKAGE = "assistant-demo"
GENERATE = "assistant_demo_figures_generate"
DELETE = "assistant_demo_figures_delete"


@pytest.fixture
def demo_app(tmp_path):
    """Install the test plugin's distribution metadata on sys.path, then remove it."""
    site = tmp_path / "site"
    dist = site / "scitex_assistant_demo-0.1.dist-info"
    dist.mkdir(parents=True)
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: scitex-assistant-demo\nVersion: 0.1\n"
    )
    (dist / "entry_points.txt").write_text(
        f"[scitex.apis]\n{PACKAGE} = tests.apps.llm_app.assistant_test_api:PLUGIN\n"
    )
    sys.path.insert(0, str(site))
    importlib.invalidate_caches()
    with override_settings(
        BASE_DIR=tmp_path,
        SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
        SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS=True,
        SCITEX_HUB_ASSISTANT_ACTION_MODULES=(),
        SCITEX_HUB_CHAT_PROJECT_API_PACKAGES=(PACKAGE,),
        SCITEX_API_ENABLED_OPERATIONS=(
            f"{PACKAGE}.figures.generate",
            f"{PACKAGE}.figures.delete",
        ),
    ):
        yield tmp_path
    sys.path.remove(str(site))
    importlib.invalidate_caches()


def _user_project(base: Path, username: str, slug: str = "survey"):
    user = User.objects.create_user(username)
    project = Project.objects.create(name=slug, slug=slug, owner=user)
    root = base / "data" / "users" / username / "proj" / slug
    root.mkdir(parents=True)
    return user, project, root


def _call(call_id: str, name: str, arguments: dict) -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


def _send(client, prompt, project_ref, *, package=PACKAGE, **extra):
    destination = client.get(reverse("llm_app:api_current_model")).json()["destination"]
    return _stream(
        client.post(
            reverse("llm_app:api_chat_stream"),
            {
                "prompt": prompt,
                "destination_id": destination["id"],
                "context": {
                    "page": f"/apps/{package}/?project={project_ref}",
                    "project_slug": project_ref,
                },
                **extra,
            },
            content_type="application/json",
        )
    )


@pytest.mark.django_db(transaction=True)
def test_assistant_runs_the_apps_operation_for_the_selected_project(
    demo_app, default_destination
):
    # Arrange: the model asks for a figure and tries to name another project.
    user, _project, root = _user_project(demo_app, "ops-owner")
    arguments = {"title": "Monthly CPI", "project": "someone-else/theirs"}
    replies = [
        {"content": None, "tool_calls": [_call("c1", GENERATE, arguments)]},
        {"content": "Figure generated."},
    ]
    with _Provider(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        events = _send(client, "plot this month's CPI", "ops-owner/survey")

    # Assert
    first, second = provider.requests
    tools = {t["function"]["name"]: t["function"] for t in first["body"]["tools"]}
    tool_reply = json.loads(second["body"]["messages"][-1]["content"])
    end = next(e for e in events if e["type"] == "tool_end")
    steps = list(AssistantStep.objects.filter(user=user).values_list("kind", "status"))
    assert (
        sorted(tools),
        "project" in tools[GENERATE]["parameters"]["properties"],
        (root / "figures" / "fig-1.txt").read_text(),
        tool_reply["ok"],
        tool_reply["data"]["project"],
        (end["status"], end["url"]),
        [e["text"] for e in events if e["type"] == "chunk"],
        steps,
    ) == (
        [DELETE, GENERATE],
        False,
        "Monthly CPI",
        True,
        "ops-owner/survey",
        ("ok", "/apps/assistant-demo/figures/fig-1/?project=ops-owner/survey"),
        ["Figure generated."],
        [("model", "ok"), ("action", "ok"), ("model", "ok")],
    )


@pytest.mark.django_db(transaction=True)
def test_a_delete_runs_only_after_the_user_confirms_and_only_once(
    demo_app, default_destination
):
    # Arrange
    user, _project, root = _user_project(demo_app, "ops-confirm")
    figure = root / "figures" / "fig-1.txt"
    figure.parent.mkdir()
    figure.write_text("old")
    replies = [
        {"content": None, "tool_calls": [_call("d1", DELETE, {"figure_id": "fig-1"})]},
        {"content": "Please confirm the deletion in the pane."},
        {"content": "Deleted."},
        {"content": "Nothing to do."},
    ]
    with _Provider(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        asked = _send(client, "delete fig-1", "ops-confirm/survey")
        kept = figure.exists()
        (confirm,) = [e for e in asked if e["type"] == "confirm"]
        confirmed = _send(
            client,
            "Confirm: Delete a figure from the project",
            "ops-confirm/survey",
            confirm_token=confirm["token"],
        )
        replayed = _send(
            client,
            "Confirm again",
            "ops-confirm/survey",
            confirm_token=confirm["token"],
        )

    # Assert
    actions = list(
        AssistantStep.objects.filter(user=user, kind="action").values_list(
            "name", "status"
        )
    )
    assert (
        kept,
        confirm["name"],
        confirm["arguments"],
        [(e["type"], e.get("status")) for e in confirmed if e["type"] == "tool_end"],
        figure.exists(),
        [e["type"] for e in replayed],
        actions,
    ) == (
        True,
        "Delete a figure from the project",
        {"figure_id": "fig-1"},
        [("tool_end", "ok")],
        False,
        ["context", "chunk", "done"],
        [(DELETE, "confirmed"), (DELETE, "ok")],
    )


@pytest.mark.django_db(transaction=True)
def test_another_users_confirmation_token_runs_nothing(demo_app, default_destination):
    # Arrange: the owner's pending delete; a second user presents its token.
    owner, _p, root = _user_project(demo_app, "ops-victim")
    figure = root / "figures" / "fig-1.txt"
    figure.parent.mkdir()
    figure.write_text("keep")
    intruder, _q, _r = _user_project(demo_app, "ops-intruder")
    replies = [
        {"content": None, "tool_calls": [_call("d1", DELETE, {"figure_id": "fig-1"})]},
        {"content": "Confirm it in the pane."},
        {"content": "No."},
    ]
    with _Provider(replies) as provider:
        default_destination(provider.base)
        victim = Client()
        victim.force_login(owner)
        (confirm,) = [
            e
            for e in _send(victim, "delete fig-1", "ops-victim/survey")
            if e["type"] == "confirm"
        ]
        other = Client()
        other.force_login(intruder)

        # Act
        events = _send(
            other, "Confirm", "ops-intruder/survey", confirm_token=confirm["token"]
        )

    # Assert
    assert (
        figure.read_text(),
        [e["type"] for e in events],
        AssistantStep.objects.get(confirm_token=confirm["token"]).status,
    ) == ("keep", ["context", "chunk", "done"], "needs_confirmation")


@pytest.mark.django_db(transaction=True)
def test_operations_are_offered_only_for_an_opted_in_app_and_own_project(
    demo_app, default_destination
):
    # Arrange
    user, _project, _root = _user_project(demo_app, "ops-scope")
    _other, _p, _r = _user_project(demo_app, "ops-stranger")
    with _Provider([{"content": "a"}, {"content": "b"}, {"content": "c"}]) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        _send(client, "hi", "ops-scope/survey", package="other-app")
        _send(client, "hi", "ops-stranger/survey")
        with override_settings(SCITEX_HUB_CHAT_PROJECT_API_PACKAGES=()):
            _send(client, "hi", "ops-scope/survey")

    # Assert: no tools anywhere, so every request streamed plain text.
    assert [("tools" in r["body"], r["body"]["stream"]) for r in provider.requests] == [
        (False, True),
        (False, True),
        (False, True),
    ]


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_ASSISTANT_MAX_STEPS=1)
def test_a_turn_stops_at_its_step_limit(demo_app, default_destination):
    # Arrange: two figure steps in one round; the limit allows one.
    user, _project, _root = _user_project(demo_app, "ops-limit")
    calls = [
        _call("s1", GENERATE, {"title": "one"}),
        _call("s2", GENERATE, {"title": "two"}),
    ]
    replies = [{"content": None, "tool_calls": calls}, {"content": "Stopped at one."}]
    with _Provider(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        events = _send(client, "make two figures", "ops-limit/survey")

    # Assert
    final = provider.requests[-1]["body"]
    assert (
        [e["status"] for e in events if e["type"] == "tool_end"],
        "tools" in final,
        "limit of this turn" in final["messages"][-1]["content"],
        AssistantStep.objects.filter(user=user, kind="action").count(),
    ) == (["ok", "refused"], False, True, 1)
