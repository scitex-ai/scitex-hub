"""The pane reaches projects like the rest of the Hub, and says why a tool is missing.

ADR-0005 PR 1. Before: the pane resolved only the user's own project named by
``slug`` / ``<me>/slug``, never offered the Hub's own operations (the project
check ``hub.projects.validate``, ``hub.files.*``), and dropped tools without a
word, so the model answered "I cannot reach that tool".

Real pieces only: the real test plugin under a temporary distribution
(conftest ``demo_app``), the Hub's own dock plugin, real users, projects and
memberships, the Hub's URLconf through Django's test client, and a local
OpenAI-compatible HTTP server standing in for the AI provider.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import translation

from apps.infra.llm_app.assistant import availability as av
from apps.infra.llm_app.assistant.actions import resolve_project
from apps.infra.project_app.models import Project, ProjectMembership
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import (
    _Provider,
    _stream,
)

PACKAGE = "assistant-demo"
GENERATE = "assistant_demo_figures_generate"
DELETE = "assistant_demo_figures_delete"
VALIDATE = "hub_projects_validate"
FILES_LIST = "hub_files_list"
FILES_CREATE = "hub_files_create"
PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _user_project(base: Path, username: str, slug: str = "survey"):
    user = User.objects.create_user(username)
    project = Project.objects.create(name=slug, slug=slug, owner=user)
    root = base / "data" / "users" / username / "proj" / slug
    root.mkdir(parents=True)
    return user, project, root


def _member(project, username: str, level: str):
    user = User.objects.create_user(username)
    ProjectMembership.objects.create(project=project, user=user, permission_level=level)
    return user


def _call(call_id: str, name: str, arguments: dict) -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


def _send(client, prompt, page, project_ref=""):
    destination = client.get(reverse("llm_app:api_current_model")).json()["destination"]
    return _stream(
        client.post(
            reverse("llm_app:api_chat_stream"),
            {
                "prompt": prompt,
                "destination_id": destination["id"],
                "context": {"page": page, "project_slug": project_ref},
            },
            content_type="application/json",
        )
    )


def _tools(request) -> list[str]:
    return sorted(t["function"]["name"] for t in request["body"].get("tools", []))


def _system(request) -> str:
    return request["body"]["messages"][0]["content"]


def _unavailable(events) -> list[dict]:
    return [e for e in events if e["type"] == "unavailable"]


@pytest.mark.django_db(transaction=True)
def test_a_collaborator_runs_the_apps_step_on_the_owners_project_named_by_its_id(
    demo_app, default_destination
):
    # Arrange: the page names the owner's project as ``owner~slug``.
    _owner, project, root = _user_project(demo_app, "pa-owner")
    writer = _member(project, "pa-writer", "write")
    replies = [
        {"content": None, "tool_calls": [_call("c1", GENERATE, {"title": "CPI"})]},
        {"content": "Done."},
    ]
    with _Provider(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(writer)

        # Act
        events = _send(
            client,
            "plot CPI",
            f"/apps/{PACKAGE}/?project=pa-owner~survey",
            "pa-owner~survey",
        )

    # Assert
    first = provider.requests[0]
    end = next(e for e in events if e["type"] == "tool_end")
    assert (
        {GENERATE, DELETE, FILES_LIST, FILES_CREATE, VALIDATE} <= set(_tools(first)),
        end["status"],
        end["project"],
        (root / "figures" / "fig-1.txt").read_text(),
        _unavailable(events),
    ) == (True, "ok", "pa-owner/survey", "CPI", [])


@pytest.mark.django_db
def test_every_project_identifier_resolves_for_members_and_none_for_strangers():
    # Arrange
    owner = User.objects.create_user("pa-id-owner")
    project = Project.objects.create(name="lab", slug="lab", owner=owner)
    member = _member(project, "pa-id-member", "read")
    stranger = User.objects.create_user("pa-id-stranger")
    refs = ["pa-id-owner/lab", "pa-id-owner~lab", f"prj_{project.uid.hex}"]

    # Act
    found = {
        (user.username, ref): getattr(resolve_project(user, ref), "pk", None)
        for user in (owner, member, stranger)
        for ref in refs
    }

    # Assert
    assert found == {
        **{("pa-id-owner", ref): project.pk for ref in refs},
        **{("pa-id-member", ref): project.pk for ref in refs},
        **{("pa-id-stranger", ref): None for ref in refs},
    }


@pytest.mark.django_db(transaction=True)
def test_the_hub_project_check_runs_without_a_project_and_the_rest_is_reported(
    demo_app, default_destination
):
    # Arrange: a page outside any app, no project selected.
    user = User.objects.create_user("pa-check")
    replies = [
        {
            "content": None,
            "tool_calls": [_call("v1", VALIDATE, {"name": "brand-new-study"})],
        },
        {"content": "That name is free."},
    ]
    with _Provider(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        events = _send(client, "can I name a project brand-new-study?", "/projects/")

    # Assert
    first, second = provider.requests
    tool_reply = json.loads(
        [m for m in second["body"]["messages"] if m["role"] == "tool"][-1]["content"]
    )
    (notice,) = _unavailable(events)
    reasons = {item["reason"] for item in notice["items"]}
    assert (
        VALIDATE in _tools(first),
        FILES_LIST in _tools(first),
        tool_reply["ok"],
        reasons,
        notice["text"].startswith("No project is selected"),
        "Not available in this turn" in _system(first),
        [e["type"] for e in events][0],
    ) == (True, False, True, {av.NO_PROJECT}, True, True, "unavailable")


@pytest.mark.django_db(transaction=True)
def test_a_project_the_user_cannot_reach_is_reported_not_silently_dropped(
    demo_app, default_destination
):
    # Arrange: the page names someone else's project.
    _other, _p, _r = _user_project(demo_app, "pa-other")
    user = User.objects.create_user("pa-outsider")
    with _Provider([{"content": "I cannot use that project."}]) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        events = _send(
            client,
            "plot CPI",
            f"/apps/{PACKAGE}/?project=pa-other/survey",
            "pa-other/survey",
        )

    # Assert
    first = provider.requests[0]
    (notice,) = _unavailable(events)
    dropped = next(
        i for i in notice["items"] if i["reason"] == av.PROJECT_NOT_ACCESSIBLE
    )
    assert (
        GENERATE in _tools(first),
        "Generate a figure from the project's data" in dropped["tools"],
        "not one the user owns or is a collaborator on" in _system(first),
        notice["text"].startswith("The project on this page is not yours"),
    ) == (False, True, True, True)


@pytest.mark.django_db(transaction=True)
def test_the_ai_does_not_work_in_a_project_for_somebody_who_may_only_view_it(
    demo_app, default_destination
):
    # Arrange
    _owner, project, _root = _user_project(demo_app, "pa-ro-owner")
    viewer = _member(project, "pa-viewer", "read")
    with _Provider([{"content": "ok"}]) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(viewer)

        # Act
        events = _send(
            client,
            "what files are there?",
            f"/apps/{PACKAGE}/?project=pa-ro-owner/survey",
            "pa-ro-owner/survey",
        )

    # Assert
    tools = set(_tools(provider.requests[0]))
    (notice,) = _unavailable(events)
    assert (
        FILES_LIST in tools,
        GENERATE in tools,
        FILES_CREATE in tools,
        [i["reason"] for i in notice["items"]],
        notice["text"].startswith("You can only view this project"),
    ) == (False, False, False, [av.READ_ONLY], True)


@pytest.mark.django_db(transaction=True)
def test_a_model_that_runs_no_tools_is_told_why_and_so_is_the_user(
    demo_app, default_destination
):
    # Arrange
    user, _project, _root = _user_project(demo_app, "pa-notools")
    with override_settings(SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS=False):
        with _Provider([{"content": "I can only talk here."}]) as provider:
            default_destination(provider.base)
            client = Client()
            client.force_login(user)

            # Act
            events = _send(
                client,
                "plot CPI",
                f"/apps/{PACKAGE}/?project=pa-notools/survey",
                "pa-notools/survey",
            )

    # Assert
    first = provider.requests[0]
    (notice,) = _unavailable(events)
    assert (
        "tools" in first["body"],
        [i["reason"] for i in notice["items"]],
        "this AI model cannot run tools" in _system(first),
        "cannot run app actions" in notice["text"],
    ) == (False, [av.MODEL_WITHOUT_TOOLS], True, True)


@pytest.mark.django_db(transaction=True)
def test_an_app_not_enabled_for_the_pane_is_reported(demo_app, default_destination):
    # Arrange: the app serves its steps, but this site has not opted it in.
    user, _project, _root = _user_project(demo_app, "pa-gated")
    with override_settings(SCITEX_HUB_CHAT_PROJECT_API_PACKAGES=()):
        with _Provider([{"content": "ok"}]) as provider:
            default_destination(provider.base)
            client = Client()
            client.force_login(user)

            # Act
            events = _send(
                client,
                "plot CPI",
                f"/apps/{PACKAGE}/?project=pa-gated/survey",
                "pa-gated/survey",
            )

    # Assert
    (notice,) = _unavailable(events)
    gated = next(i for i in notice["items"] if i["reason"] == av.APP_NOT_ENABLED)
    assert (
        GENERATE in _tools(provider.requests[0]),
        "Generate a figure from the project's data" in gated["tools"],
        FILES_LIST in _tools(provider.requests[0]),
    ) == (False, True, True)


def test_the_sentences_name_a_few_tools_then_count_the_rest():
    # Arrange
    items = av.grouped(
        [(av.NO_PROJECT, f"Step {n}") for n in range(1, 7)]
        + [(av.NO_PROJECT, "Step 1"), (av.READ_ONLY, "Edit")]
    )

    # Act
    with translation.override("en"):
        text = av.user_note(items)
    note = av.model_note(items)

    # Assert
    assert (
        [(i.reason, len(i.tools)) for i in items],
        text,
        note.splitlines()[1],
    ) == (
        [(av.NO_PROJECT, 6), (av.READ_ONLY, 1)],
        "No project is selected, so the assistant cannot use: Step 1, Step 2, "
        "Step 3, Step 4 and 2 more. Choose a project to use them. You can only "
        "view this project, so the assistant cannot use: Edit.",
        "- Step 1, Step 2, Step 3, Step 4 and 2 more: no project is selected; "
        "the user can choose one in the project selector.",
    )


def test_the_user_sentence_is_in_japanese_for_a_japanese_user():
    # Arrange: compile the catalogues as the deployed image does.
    script = PROJECT_ROOT / "scripts" / "i18n" / "compile_catalogs.py"
    subprocess.run([sys.executable, str(script)], cwd=PROJECT_ROOT, check=True)
    translation.trans_real._translations.clear()
    items = av.grouped([(av.NO_PROJECT, "ファイル一覧")])

    # Act
    text = av.user_note(items, language="ja")

    # Assert
    assert text == (
        "プロジェクトが選択されていないため、AI は次を使えません: ファイル一覧。"
        "使うにはプロジェクトを選択してください。"
    )


# Deleting a file and resetting the project come from project_operations.py
# only: the generic Hub list (hub_operations.py, ``hub.projects.*``) never
# offers them, so its gates and the reset's confirmation cannot be skipped.
RESET = "hub_projects_reset"


def _offered(user, project):
    from apps.infra.llm_app.assistant.actions import ActionContext, actions_for

    ctx = ActionContext(request=None, user=user, project=project, page="/project/")
    return {a.name: a for a in actions_for(ctx)}


@pytest.mark.django_db
@override_settings(SCITEX_HUB_PROJECT_RESET_ENABLED=True)
def test_a_collaborator_who_may_not_reset_is_not_offered_the_reset(tmp_path):
    # Arrange: a writer may edit the owner's project but not reset it.
    _owner, project, _root = _user_project(tmp_path, "rs-owner")
    writer = _member(project, "rs-writer", "write")

    # Act
    offered = _offered(writer, project)

    # Assert
    assert RESET not in offered


@pytest.mark.django_db
@override_settings(SCITEX_HUB_PROJECT_RESET_ENABLED=True)
def test_the_owners_reset_waits_for_the_users_confirm(tmp_path):
    # Arrange
    owner, project, _root = _user_project(tmp_path, "rs-self")

    # Act
    reset = _offered(owner, project)[RESET]

    # Assert: project_operations' action (it fills ``confirm`` itself), confirmed.
    assert (reset.destructive, reset.parameters["properties"]) == (True, {})
