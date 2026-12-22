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

import json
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
        # Not a figure request: the finish gate's figure check is tested in
        # test_assistant_finish_gate.py.
        events = _send(client, "run this month's CPI step", "ops-owner/survey")

    # Assert
    first, second = provider.requests
    tools = {t["function"]["name"]: t["function"] for t in first["body"]["tools"]}
    # The Hub's own project/file operations sit beside the app's (ADR-0005).
    app_tools = sorted(name for name in tools if not name.startswith("hub_"))
    tool_reply = json.loads(
        [m for m in second["body"]["messages"] if m["role"] == "tool"][-1]["content"]
    )
    end = next(e for e in events if e["type"] == "tool_end")
    steps = list(AssistantStep.objects.filter(user=user).values_list("kind", "status"))
    assert (
        app_tools,
        "hub_files_list" in tools,
        "project" in tools[GENERATE]["parameters"]["properties"],
        (root / "figures" / "fig-1.txt").read_text(),
        tool_reply["ok"],
        tool_reply["data"]["project"],
        (end["status"], end["url"]),
        [e["text"] for e in events if e["type"] == "chunk"],
        steps,
    ) == (
        [DELETE, GENERATE],
        True,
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

    # Assert: the app's steps nowhere (another app's page, a stranger's
    # project, an app not opted in); only the Hub's own operations that need
    # no project (ADR-0005: the project check stays reachable).
    def app_tools(request):
        return [
            t["function"]["name"]
            for t in request["body"].get("tools", [])
            if t["function"]["name"].startswith("assistant_demo_")
        ]

    assert [
        (app_tools(r), "hub_projects_validate" in str(r["body"].get("tools")))
        for r in provider.requests
    ] == [([], True), ([], True), ([], True)]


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


PUBLISH = "assistant_demo_reports_publish"


@pytest.mark.django_db(transaction=True)
@pytest.mark.guards(
    defect="rehearsal 5: the user asked 「公開？」 (a question) and the pane published"
)
def test_a_publish_waits_for_the_confirm_button_and_a_question_does_not_run_it(
    demo_app, default_destination, compiled_catalogs
):
    # Arrange: the model calls publish twice (after the user's question, too).
    from django.test import override_settings
    from django.utils import translation

    user, _project, _root = _user_project(demo_app, "ops-publish")
    replies = [
        {"content": None, "tool_calls": [_call("p1", PUBLISH, {})]},
        {"content": "公開するにはボタンで確認してください。"},
        {"content": None, "tool_calls": [_call("p2", PUBLISH, {})]},
        {"content": "ボタンで確認してください。"},
    ]
    enabled = (f"{PACKAGE}.figures.generate", f"{PACKAGE}.reports.publish")
    with (
        _Provider(replies) as provider,
        override_settings(SCITEX_API_ENABLED_OPERATIONS=enabled),
        translation.override("en"),
    ):
        default_destination(provider.base)
        client = Client()
        client.force_login(user)
        client.cookies["django_language"] = "ja"

        # Act
        first = _send(client, "レポートを公開して", "ops-publish/survey")
        question = _send(client, "公開？", "ops-publish/survey")

    # Assert: never run without the button; the card says why, in Japanese.
    (confirm,) = [e for e in first if e["type"] == "confirm"]
    runs = AssistantStep.objects.filter(user=user, kind="action", status="ok").count()
    assert (
        "ほかの人にも見える" in confirm["question"],
        confirm["button"].startswith("実行する"),
        [e["status"] for e in question if e["type"] == "tool_end"],
        runs,
    ) == (True, True, ["needs_confirmation"], 0)


@pytest.mark.django_db(transaction=True)
@pytest.mark.guards(
    defect="rehearsal 6: a reload lost the Confirm card and the model kept "
    "pointing at the button that was gone"
)
def test_a_pending_confirmation_survives_a_reload_and_a_new_request_gets_a_new_card(
    demo_app, default_destination, compiled_catalogs
):
    # Arrange: publish is asked for, then asked for again after a reload.
    import re

    from django.test import override_settings
    from django.utils import translation

    user, _project, _root = _user_project(demo_app, "ops-reload")
    publish = "assistant_demo_reports_publish"
    replies = [
        {"content": None, "tool_calls": [_call("p1", publish, {})]},
        {"content": "ボタンで確認してください。"},
        {"content": None, "tool_calls": [_call("p2", publish, {})]},
        {"content": "新しい確認ボタンを出しました。"},
    ]
    enabled = (f"{PACKAGE}.figures.generate", f"{PACKAGE}.reports.publish")
    page = f"/apps/{PACKAGE}/?project=ops-reload/survey"
    with (
        _Provider(replies) as provider,
        override_settings(SCITEX_API_ENABLED_OPERATIONS=enabled),
        translation.override("en"),
    ):
        default_destination(provider.base)
        client = Client()
        client.force_login(user)
        client.cookies["django_language"] = "ja"

        # Act
        first = _send(client, "レポートを公開して", "ops-reload/survey")
        reloaded = client.get(
            "/chat/", {"embed": "1", "ctx_path": page}
        ).content.decode()
        again = _send(client, "公開してください", "ops-reload/survey")
        system = provider.requests[0]["body"]["messages"][0]["content"]

    # Assert: the reloaded page carries the card; asking again makes a new one.
    found = re.search(
        r"<script type=\"application/json\" data-ai-pending-confirmations>(.*?)</script>",
        reloaded,
        re.S,
    )
    cards = json.loads(found.group(1)) if found else []
    (card_one,) = [e for e in first if e["type"] == "confirm"]
    (card_two,) = [e for e in again if e["type"] == "confirm"]
    assert (
        [c["token"] for c in cards],
        "ほかの人にも見える" in cards[0]["question"] if cards else False,
        card_two["token"] != card_one["token"],
        "call the tool again so a new Confirm" in system,
    ) == ([card_one["token"]], True, True, True)


@pytest.mark.django_db(transaction=True)
@pytest.mark.guards(
    defect="rehearsal 7: one request made the model call publish six times, "
    "leaving six Confirm cards"
)
def test_one_turn_asks_for_one_confirmation_then_answers_without_tools(
    demo_app, default_destination
):
    # Arrange: the model calls publish three times at once.
    import re

    from django.test import override_settings

    user, _project, _root = _user_project(demo_app, "ops-once")
    publish = "assistant_demo_reports_publish"
    replies = [
        {
            "content": None,
            "tool_calls": [_call(f"p{i}", publish, {}) for i in range(3)],
        },
        {"content": "Press Confirm below to publish."},
    ]
    enabled = (f"{PACKAGE}.figures.generate", f"{PACKAGE}.reports.publish")
    page = f"/apps/{PACKAGE}/?project=ops-once/survey"
    with (
        _Provider(replies) as provider,
        override_settings(SCITEX_API_ENABLED_OPERATIONS=enabled),
    ):
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        events = _send(client, "publish the report", "ops-once/survey")
        reloaded = client.get(
            "/chat/", {"embed": "1", "ctx_path": page}
        ).content.decode()

    # Assert: one card and one pending call; the last round offers no tools.
    found = re.search(r"data-ai-pending-confirmations>(.*?)</script>", reloaded, re.S)
    final = provider.requests[-1]["body"]
    assert (
        len([e for e in events if e["type"] == "confirm"]),
        AssistantStep.objects.filter(user=user, status="needs_confirmation").count(),
        len(json.loads(found.group(1))) if found else -1,
        "tools" in final,
        "Call no tools" in final["messages"][-1]["content"],
        len(provider.requests),
    ) == (1, 1, 1, False, True, 2)
