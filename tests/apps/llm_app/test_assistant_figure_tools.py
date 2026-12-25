"""The pane can always make figures, and says so truthfully when it cannot.

Operator, 2026-12-22 (uids 3406, 3408): the pane's AI answered a figure
request with "この環境ではまだ図を作れません" — with the container tools off by
default and the figure tools offered only on a page whose app listed them,
it had no FigRecipe tool and invented a limit of "this environment". Now the
container tools are on by default, the figure tools (``figrecipe_*``,
``plt_*``) and the Hub's own operations are offered on every page, and the
system text names the figure tools, or states the fact that leaves the model
without them (uid 3403: "can't is can't, failure is failure").

Real pieces only: real users and projects, Django's real cache, the pane's
real tool selection, the Hub's URLconf through Django's test client, a fresh
interpreter for the settings default, and a local OpenAI-compatible server
standing in for the AI provider.
"""

import itertools
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.urls import reverse

from apps.infra.llm_app.assistant import container_catalogue
from apps.infra.llm_app.assistant import container_operations as co
from apps.infra.llm_app.assistant.actions import ActionContext, candidate_actions
from apps.infra.project_app.models import Project
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import (
    _Provider,
    _stream,
)

pytestmark = pytest.mark.django_db
_users = itertools.count()
PROJECT_ROOT = Path(__file__).resolve().parents[3]

FIGURE = "figrecipe_plt_plot"
STATS = "stats_run_test"
TOOLS = [
    {
        "name": FIGURE,
        "description": "Create a publication-ready figure from a spec.",
        "schema": {"type": "object", "properties": {"spec": {"type": "object"}}},
    },
    {
        "name": STATS,
        "description": "Execute a statistical test on provided data.",
        "schema": {"type": "object", "properties": {"test_name": {"type": "string"}}},
    },
]
SPECS = [co.ToolSpec(t["name"], t["description"], t["schema"]) for t in TOOLS]
#: Pages of apps that have nothing to do with figures, and Hub pages.
NON_FIGURE_PAGES = ("/apps/writer/", "/apps/seri/", "/projects/", "/")


@pytest.fixture
def pane(tmp_path):
    """The container tools on, and no app listing any tool for its page.

    The image is a fresh sandbox folder, so its version (the catalogue's
    cache key) is this test's own and starts with an empty catalogue.
    """
    image = tmp_path / f"sandbox-{uuid.uuid4().hex}"
    image.mkdir()
    with override_settings(
        BASE_DIR=tmp_path,
        SINGULARITY_IMAGE_PATH=str(image),
        SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED=True,
        SCITEX_HUB_ASSISTANT_CONTAINER_GROUPS=(),
        SCITEX_HUB_ASSISTANT_APP_TOOLS={},
        SCITEX_HUB_ASSISTANT_ACTION_MODULES=(),
        SCITEX_HUB_CHAT_PROJECT_API_PACKAGES=(),
        SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
        SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS=True,
    ):
        yield tmp_path


def _context(page="/apps/writer/", groups=None):
    user = User.objects.create_user(f"fig-user-{next(_users)}")
    if groups is not None:
        user.profile.mcp_preferences = groups
        user.profile.save(update_fields=["mcp_preferences"])
    return ActionContext(request=None, user=user, page=page)


def _offered(ctx) -> set:
    return {a.name for a in co.container_actions(ctx, catalogue=SPECS)}


def _note(ctx, **settings) -> str:
    with override_settings(**settings):
        actions = co.container_actions(ctx, catalogue=SPECS)
        return co.figure_tools_note(ctx, actions, catalogue=SPECS)


# --- the default ------------------------------------------------------------


def test_the_container_tools_are_on_by_default():
    # Arrange: a fresh interpreter whose environment does not set the switch.
    env = {
        k: v
        for k, v in os.environ.items()
        if k != "SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED"
    }
    code = (
        "from config.settings import settings_chat as s; "
        "print(s.SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED)"
    )
    # Act
    out = subprocess.run(
        [sys.executable, "-c", code],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    # Assert
    assert out.stdout.strip().splitlines()[-1] == "True"


# --- offered on every page --------------------------------------------------


@pytest.mark.parametrize("path", NON_FIGURE_PAGES)
def test_the_figure_tools_are_offered_on_a_page_of_any_app(pane, path):
    # Arrange
    ctx = _context(page=path)
    # Act
    offered = _offered(ctx)
    # Assert
    assert FIGURE in offered


def test_other_tools_still_need_the_page_s_app_patterns(pane):
    # Arrange
    ctx = _context(page="/apps/writer/")
    # Act
    offered = _offered(ctx)
    # Assert
    assert STATS not in offered


@pytest.mark.parametrize("path", NON_FIGURE_PAGES)
def test_the_hub_s_own_operations_are_offered_on_every_page(pane, path):
    # Arrange
    ctx = _context(page=path)
    # Act
    names = {a.name for a in candidate_actions(ctx)}
    # Assert
    assert "hub_projects_validate" in names


def test_a_never_offered_group_stays_out_on_every_page(pane):
    # Arrange
    ctx = _context(page="/apps/writer/")
    hub_tool = co.ToolSpec("hub_project_delete", "Delete a Hub project.", {})
    # Act
    offered = {a.name for a in co.container_actions(ctx, catalogue=[*SPECS, hub_tool])}
    # Assert
    assert "hub_project_delete" not in offered


# --- what the model is told -------------------------------------------------


def test_the_note_names_the_figure_tools_when_they_are_offered(pane):
    # Arrange
    ctx = _context()
    # Act
    note = _note(ctx)
    # Assert
    assert FIGURE in note


def test_the_note_says_the_server_switched_them_off(pane):
    # Arrange
    ctx = _context()
    # Act
    note = _note(ctx, SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED=False)
    # Assert
    assert "switched off on this server" in note


def test_without_a_figure_group_the_server_switched_them_off(pane):
    # Arrange
    ctx = _context()
    # Act
    note = _note(ctx, SCITEX_HUB_ASSISTANT_CONTAINER_GROUPS=("stats",))
    # Assert
    assert "switched off on this server" in note


def test_the_note_says_the_user_switched_them_off(pane):
    # Arrange
    ctx = _context(groups={"PLT": False})
    # Act
    note = _note(ctx)
    # Assert
    assert "The user switched the figure tools" in note


def test_the_note_says_they_are_still_being_listed(pane):
    # Arrange: this test's image has nothing listed yet.
    ctx = _context()
    # Act
    note = co.figure_tools_note(ctx, [])
    # Assert
    assert "still being listed" in note


def test_the_note_says_the_image_has_no_figure_tools(pane):
    # Arrange
    ctx = _context()
    stats_only = [s for s in SPECS if s.name == STATS]
    # Act
    note = co.figure_tools_note(ctx, [], catalogue=stats_only)
    # Assert
    assert "has no figure tools" in note


def test_a_tool_left_out_by_a_pane_gate_adds_no_note(pane):
    # Arrange: the image has figure tools; a gate (no project) left them out.
    ctx = _context()
    # Act
    note = co.figure_tools_note(ctx, [], catalogue=SPECS)
    # Assert
    assert note == ""


# --- a whole pane turn ------------------------------------------------------


def _writer_turn(base, default_destination, **settings) -> dict:
    """One pane turn on the Writer page with a project; the provider's request."""
    username = f"fig-turn-{next(_users)}"
    user = User.objects.create_user(username)
    Project.objects.create(name="lab", slug="lab", owner=user)
    root = base / "data" / "users" / username / "proj" / "lab"
    root.mkdir(parents=True)
    container_catalogue.store_catalogue(
        container_catalogue.project_version(username, root), TOOLS
    )
    with override_settings(**settings), _Provider([{"content": "ok"}]) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)
        destination = client.get(reverse("llm_app:api_current_model")).json()[
            "destination"
        ]
        _stream(
            client.post(
                reverse("llm_app:api_chat_stream"),
                {
                    "prompt": "図を作って",
                    "destination_id": destination["id"],
                    "context": {
                        "ctx_path": "/apps/writer/",
                        "ctx_title": "Writer · SciTeX",
                        "project_slug": "lab",
                    },
                },
                content_type="application/json",
            )
        )
    return provider.requests[0]["body"]


def _system_text(body: dict) -> str:
    return body["messages"][0]["content"]


def test_a_writer_turn_offers_the_figure_tool(pane, default_destination):
    # Arrange
    base = pane
    # Act
    body = _writer_turn(base, default_destination)
    # Assert
    assert FIGURE in {t["function"]["name"] for t in body.get("tools", [])}


def test_a_writer_turn_s_system_text_names_the_figure_tool(pane, default_destination):
    # Arrange
    base = pane
    # Act
    body = _writer_turn(base, default_destination)
    # Assert
    assert f"your figure tools are {FIGURE}" in _system_text(body)


def test_a_turn_with_the_tools_switched_off_says_so(pane, default_destination):
    # Arrange
    base = pane
    # Act
    body = _writer_turn(
        base,
        default_destination,
        SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED=False,
    )
    # Assert
    assert "switched off on this server" in _system_text(body)


# EOF
