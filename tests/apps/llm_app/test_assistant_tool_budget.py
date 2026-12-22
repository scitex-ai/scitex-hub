"""Each request carries the tools that fit its destination, the relevant first.

Dev, 2026-12-22 (user cc-cloud-check, project pane-check): the container
catalogue listed 474 tools and the pane sent 228 of them, 347 KB of tool
definitions, so Groq refused every figure turn before the model answered
(``maximum number of items is 128``; 128 and 64 tools: over its 8000
tokens-per-minute limit). The pane now sends the page's own actions and the
container tools most relevant to the user's message, within the serving
destination's budget (``assistant.tool_budget``).

Real pieces: real users, projects, Django's cache, the pane's real tool
selection through the Hub's URLconf, and a local OpenAI-compatible server
standing in for the provider. The catalogue is a 474-tool listing shaped
like the dev image's (groups, names, descriptions, schemas).
"""

import itertools
import json
import uuid

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.urls import reverse

from apps.infra.llm_app.assistant import container_catalogue
from apps.infra.llm_app.assistant import container_operations as co
from apps.infra.llm_app.assistant import tool_budget as tb
from apps.infra.llm_app.assistant.actions import ActionResult, AssistantAction
from apps.infra.llm_app.assistant.destinations import _entry
from apps.infra.llm_app.models import AssistantStep
from apps.infra.project_app.models import Project
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import (
    _Provider,
    _stream,
)

_users = itertools.count()

# --- a catalogue shaped like the dev image's (474 tools) --------------------

#: group: (count, name stems, description)
GROUPS = {
    "figrecipe": (
        150,
        ("plot_line", "plot_scatter", "plot_bar", "compose", "crop", "plot_sine"),
        "Plot data as a publication-ready figure (line, scatter, "
        "bar) with mm-precise layout and save it to the project.",
    ),
    "plt": (
        60,
        ("plot", "subplots", "legend"),
        "Draw a matplotlib chart and save the figure.",
    ),
    "stats": (
        40,
        ("run_test", "describe", "correlation", "anova"),
        "Run a statistical test or summary statistics on survey, "
        "questionnaire or table data and report p-values and effect "
        "sizes.",
    ),
    "writer": (
        50,
        ("compile", "add_table", "add_figure"),
        "Compile the LaTeX manuscript or edit its tables and figures.",
    ),
    "scholar": (
        40,
        ("search_papers", "fetch_bibtex"),
        "Search literature and fetch BibTeX citations.",
    ),
    "io": (30, ("load", "save"), "Load or save a data file in the project."),
    "clew": (20, ("verify", "link"), "Verify provenance hashes of outputs."),
    "dataset": (20, ("get", "list"), "Get an open neuroscience dataset."),
    "session": (14, ("start", "list"), "Start or list a reproducible session."),
    "template": (10, ("create",), "Create a project from a template."),
    "introspect": (20, ("describe", "source"), "Describe a Python object."),
    "notebook": (20, ("run", "export"), "Run or export a Jupyter notebook."),
}


def _schema(i: int) -> dict:
    return {
        "type": "object",
        "properties": {
            name: {"type": "string", "description": f"The {name} of item {i}."}
            for name in (
                "data",
                "x",
                "y",
                "title",
                "output_path",
                "style",
                "width_mm",
                "height_mm",
                "format",
                "options",
            )
        },
        "required": ["data"],
    }


def _catalogue() -> list[dict]:
    tools = []
    for group, (count, stems, description) in GROUPS.items():
        for i in range(count):
            stem = stems[i % len(stems)]
            tools.append(
                {
                    "name": f"{group}_{stem}_{i}",
                    "description": description,
                    "schema": _schema(i),
                }
            )
    return tools


CATALOGUE = _catalogue()
SPECS = [co.ToolSpec(t["name"], t["description"], t["schema"]) for t in CATALOGUE]


def test_the_fixture_catalogue_has_the_dev_image_s_size():
    # Arrange
    figure_groups = co.FIGURE_GROUPS
    # Act
    figures = [s for s in SPECS if s.group in figure_groups]
    # Assert
    assert (len(SPECS), len(figures)) == (474, 210)


# --- the destination's budget ----------------------------------------------


def _destination(**fields):
    return _entry(
        {
            "provider": "P",
            "model": "m",
            "api_base": "http://127.0.0.1:9/v1",
            "tools": True,
            **fields,
        }
    )


def test_an_entry_without_a_budget_gets_the_deployment_default():
    # Arrange
    entry = _destination()
    # Act
    budget = entry.tool_budget()
    # Assert
    assert budget == (128, 6000)


def test_an_entry_s_own_budget_is_read_from_its_configuration():
    # Arrange
    entry = _destination(max_tools=40, tool_tokens=50000)
    # Act
    budget = entry.tool_budget()
    # Assert
    assert budget == (40, 50000)


def test_a_known_context_gives_a_quarter_of_it_to_the_tools():
    # Arrange
    entry = _destination(context_tokens=262144)
    # Act
    budget = entry.tool_budget()
    # Assert
    assert budget == (128, 65536)


@override_settings(
    SCITEX_HUB_ASSISTANT_MAX_TOOLS=64, SCITEX_HUB_ASSISTANT_TOOL_TOKENS=9000
)
def test_the_deployment_default_is_read_from_the_settings():
    # Arrange
    entry = _destination()
    # Act
    budget = entry.tool_budget()
    # Assert
    assert budget == (64, 9000)


def test_a_negative_budget_leaves_the_entry_out():
    # Arrange
    raw = {"provider": "P", "model": "m", "api_base": "http://x/v1", "max_tools": -1}

    # Act
    def build():
        return _entry(raw)

    # Assert
    with pytest.raises(ValueError, match="max_tools"):
        build()


# --- selection --------------------------------------------------------------


def _core(name: str) -> AssistantAction:
    return AssistantAction(
        name=name,
        app="Hub",
        title=name,
        description=f"{name} of the project.",
        run=lambda ctx, args: ActionResult({"ok": True}),
        needs_project=False,
    )


def _container(spec: co.ToolSpec) -> AssistantAction:
    return co._action(spec, co.Container(), co.confirm_verbs())


CORE = [
    _core(n)
    for n in (
        "hub_files_list",
        "hub_files_get",
        "hub_files_create",
        "writer_compile_pdf",
        "live_paper_open",
    )
]
ALL = CORE + [_container(s) for s in SPECS]


def _select(message: str, max_tools=128, tokens=6000, actions=None):
    return tb.select(
        actions or ALL, message=message, max_tools=max_tools, token_cap=tokens
    )


def test_a_474_tool_catalogue_fits_a_groq_like_budget():
    # Arrange
    message = "sin 波の図を作って"
    # Act
    offered, report = _select(message)
    # Assert
    assert (
        len(offered) <= 128,
        sum(tb.definition_tokens(a) for a in offered) <= 6000,
        report["of"],
    ) == (True, True, len(ALL))


def test_a_figure_request_keeps_the_figrecipe_plot_tools():
    # Arrange
    message = "sin 波の図を作って"
    # Act
    offered, _ = _select(message)
    # Assert
    assert any(a.name.startswith("figrecipe_plot") for a in offered)


def test_a_survey_summary_request_prefers_the_stats_tools():
    # Arrange
    message = "アンケートを集計して"
    # Act
    offered, _ = _select(message)
    groups = [a.package for a in offered if a.container]
    # Assert
    # (the data-file tools match アンケート's "data" too, ranked below)
    assert max(set(groups), key=groups.count) == "stats"


def test_the_page_s_own_actions_are_kept_when_they_fit():
    # Arrange
    message = "sin 波の図を作って"
    # Act
    offered, report = _select(message)
    # Assert
    assert ([a for a in offered if not a.container], report["left_out_core"]) == (
        CORE,
        [],
    )


def test_a_figure_request_gets_figure_tools_even_when_the_core_fills_the_budget():
    # Arrange: a budget the page's own actions alone exhaust.
    core_cost = sum(tb.definition_tokens(a) for a in CORE)
    # Act
    offered, _ = _select("グラフを描いて", tokens=core_cost)
    # Assert
    assert any(a.package in co.FIGURE_GROUPS for a in offered)


def test_a_toolset_within_the_budget_is_sent_unchanged():
    # Arrange
    few = ALL[:12]
    # Act
    offered, report = _select("sin 波の図を作って", actions=few)
    # Assert
    assert (offered, report) == (few, {})


def test_the_offered_tools_keep_their_catalogue_order():
    # Arrange
    position = {a.name: i for i, a in enumerate(ALL)}
    # Act
    offered, _ = _select("アンケートを集計して")
    # Assert
    assert [position[a.name] for a in offered] == sorted(
        position[a.name] for a in offered
    )


def test_the_bilingual_keywords_map_japanese_to_tool_words():
    # Arrange
    message = "図と表"
    # Act
    found = tb.words(message)
    # Assert
    assert {"figure", "plot", "table"} <= found


# --- a whole pane turn ------------------------------------------------------


@pytest.fixture
def pane(tmp_path):
    """Container tools on, every container tool offered on every page."""
    image = tmp_path / f"sandbox-{uuid.uuid4().hex}"
    image.mkdir()
    with override_settings(
        BASE_DIR=tmp_path,
        SINGULARITY_IMAGE_PATH=str(image),
        SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED=True,
        SCITEX_HUB_ASSISTANT_CONTAINER_GROUPS=(),
        SCITEX_HUB_ASSISTANT_APP_TOOLS={"*": ["*"]},
        SCITEX_HUB_ASSISTANT_ACTION_MODULES=(),
        SCITEX_HUB_CHAT_PROJECT_API_PACKAGES=(),
        SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
        SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS=True,
    ):
        yield tmp_path


def _turn(base, default_destination, prompt: str):
    """One pane turn on the Writer page; the provider's request and the user."""
    username = f"budget-turn-{next(_users)}"
    user = User.objects.create_user(username)
    Project.objects.create(name="lab", slug="lab", owner=user)
    root = base / "data" / "users" / username / "proj" / "lab"
    root.mkdir(parents=True)
    container_catalogue.store_catalogue(
        container_catalogue.project_version(username, root), CATALOGUE
    )
    with _Provider([{"content": "ok"}]) as provider:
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
                    "prompt": prompt,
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
    return provider.requests[0]["body"], user


@pytest.mark.django_db
def test_a_figure_turn_sends_a_toolset_within_the_default_budget(
    pane, default_destination
):
    # Arrange
    base = pane
    # Act
    body, _ = _turn(base, default_destination, "sin 波の図を作って")
    tools = body.get("tools", [])
    size = sum(len(json.dumps(t, ensure_ascii=False).encode()) for t in tools)
    # Assert
    assert (
        0 < len(tools) <= 128,
        -(-size // 3) <= 6000,
        any(t["function"]["name"].startswith("figrecipe_plot") for t in tools),
    ) == (True, True, True)


@pytest.mark.django_db
def test_a_trimmed_toolset_is_logged_as_a_tool_budget_step(pane, default_destination):
    # Arrange
    base = pane
    # Act
    _, user = _turn(base, default_destination, "アンケートを集計して")
    step = AssistantStep.objects.get(user=user, name=tb.TOOL_BUDGET)
    # Assert
    assert (
        step.kind,
        step.arguments["offered"] < step.arguments["of"],
        step.arguments["max_tools"],
        step.arguments["tool_tokens"],
    ) == ("check", True, 128, 6000)


# EOF
