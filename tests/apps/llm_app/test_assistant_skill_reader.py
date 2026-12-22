"""The pane reads SciTeX skill pages on any page, through one reader.

Operator default 1a, 2026-12-22: the model learns how to use SciTeX tools
(FigRecipe first) from the packages' own skill pages, on every page, through
one read-only, in-process tool ``skill_read(package, name?, offset?)`` backed
by ``scitex_dev.ecosystem``. The system text carries a short index instead of
one app's whole SKILL.md.

Real pieces only: the skills of the packages installed in the Hub's venv
(``figrecipe``, scitex-dev's ``scientific``, ``scitex-cv``) read through
``scitex_dev.ecosystem``, Django's real cache and the pane's real tool
selection. Page names below are read from ``list_skills``, never written in.
"""

from __future__ import annotations

import itertools

import pytest
from django.contrib.auth.models import User
from django.test import override_settings
from scitex_dev.ecosystem import get_skill, list_skills

from apps.infra.llm_app.assistant import container_operations as co
from apps.infra.llm_app.assistant import skill_reader as sr
from apps.infra.llm_app.assistant.actions import (
    ActionContext,
    ActionResult,
    AssistantAction,
    candidate_actions,
    run_action,
)
from apps.infra.llm_app.assistant.app_prompt import app_prompt, join_texts
from apps.infra.llm_app.views.chat_prompt import _build_system_prompt
from apps.infra.workspace_app.registry import (
    ModuleConfig,
    register_module,
    unregister_module,
)
from tests.apps.llm_app.test_assistant_container_operations import (  # noqa: F401
    TOOLS,
    pane,
)

FIGURES = "figrecipe"
STANDARDS = "scientific"
APP = "scitex-cv"
#: A page of no app: only the figure tools make the reader offered here.
PLAIN_PAGE = "/project/alice/eeg/"
#: A result budget that holds any page whole (a large-context model).
LARGE = 40_000
#: Results, skill pages included (skill_budget.py), of 600 characters.
PARTS = {"SCITEX_HUB_ASSISTANT_RESULT_CHARS": 600}
PARTS["SCITEX_HUB_ASSISTANT_SKILL_RESULT_CHARS"] = 600
#: The cap of the SKILL.md dump the index replaces.
OLD_SKILL_DUMP_CHARS = 4_000
_users = itertools.count()


def _entries(namespace: str) -> list[dict]:
    return list_skills(package=namespace)[namespace]


def _names(namespace: str) -> list[str]:
    return [e["name"] for e in _entries(namespace)]


def _version(namespace: str) -> str:
    first = _entries(namespace)[0]
    return f"{first['owner']} {first['version']}"


def _ctx(page: str = PLAIN_PAGE, **kwargs) -> ActionContext:
    return ActionContext(request=None, user=None, page=page, **kwargs)


def _reader(page: str = PLAIN_PAGE, *, figures: bool = True) -> AssistantAction:
    (tool,) = sr.skill_actions(_ctx(page), figures=figures)
    return tool


def _read(arguments: dict, **ctx) -> dict:
    return run_action(_reader(), _ctx(**ctx), arguments).data


# ---- which namespaces a turn reads -----------------------------------------


def test_a_figure_turn_on_a_plain_page_reads_figrecipe_and_the_standards():
    # Arrange
    page = PLAIN_PAGE
    # Act
    namespaces = sr.turn_namespaces(page, figures=True)
    # Assert
    assert namespaces == [FIGURES, STANDARDS]


def test_an_app_page_reads_its_own_skill_first():
    # Arrange
    page = f"/apps/{APP}/"
    # Act
    namespaces = sr.turn_namespaces(page, figures=True)
    # Assert
    assert namespaces == [APP, FIGURES, STANDARDS]


def test_a_plain_page_without_figure_tools_reads_nothing():
    # Arrange
    page = PLAIN_PAGE
    # Act
    namespaces = sr.turn_namespaces(page, figures=False)
    # Assert
    assert namespaces == []


def test_an_unknown_app_page_has_no_namespace():
    # Arrange
    page = "/apps/no-such-skill-app/"
    # Act
    namespace = sr.page_namespace(page)
    # Assert
    assert namespace == ""


# ---- the index in the system text ------------------------------------------


def _figure_index(**kwargs) -> str:
    return sr.skill_index([FIGURES, STANDARDS], **kwargs)


def test_the_figure_turn_index_fits_its_budget():
    # Arrange
    limit = sr.index_chars()
    # Act
    index = _figure_index()
    # Assert
    assert len(index) <= limit


def test_the_index_is_shorter_than_the_skill_md_it_replaces():
    # Arrange
    dump = OLD_SKILL_DUMP_CHARS
    # Act
    index = _figure_index()
    # Assert
    assert len(index) < dump


def test_a_small_budget_still_bounds_the_index():
    # Arrange
    limit = 900
    # Act
    index = _figure_index(max_chars=limit)
    # Assert
    assert len(index) <= limit


def test_the_budget_comes_from_the_setting():
    # Arrange
    configured = 1_234
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_SKILL_INDEX_CHARS=configured):
        chars = sr.index_chars()
    # Assert
    assert chars == 1_234


def test_each_namespace_has_one_line_with_its_version():
    # Arrange
    expected = [f"- {FIGURES} ({_version(FIGURES)}): ", f"- {STANDARDS} ("]
    # Act
    lines = _figure_index().splitlines()
    # Assert
    assert [any(line.startswith(p) for line in lines) for p in expected] == [
        True,
        True,
    ]


def test_a_namespace_line_comes_from_the_frontmatter_what():
    # Arrange
    what = "Publication-ready matplotlib figures"
    # Act
    index = _figure_index()
    # Assert
    assert f"- {FIGURES} ({_version(FIGURES)}): {what}" in index


def test_the_index_lists_every_figrecipe_page():
    # Arrange
    pages = [n for n in _names(FIGURES) if n != "SKILL"]
    # Act
    index = _figure_index()
    # Assert
    assert [p for p in pages if f"\n- {p}: " not in index] == []


def test_the_index_names_the_mcp_pages_by_their_names():
    # Arrange
    mcp = [n for n in _names(FIGURES) if "mcp" in n.lower()]
    # Act
    index = _figure_index()
    # Assert
    assert f"MCP pages: {', '.join(mcp)}" in index


def test_the_index_states_the_read_first_rule():
    # Arrange
    rule = "read its SKILL.md first"
    # Act
    index = _figure_index()
    # Assert
    assert rule in index


def test_a_figure_index_carries_the_figure_rule():
    # Arrange
    rule = "Before your first figure tool call"
    # Act
    index = _figure_index()
    # Assert
    assert rule in index


def test_an_index_without_figrecipe_has_no_figure_rule():
    # Arrange
    namespaces = [APP]
    # Act
    index = sr.skill_index(namespaces)
    # Assert
    assert "figure tool" not in index


def test_an_index_without_the_reader_names_no_tool():
    # Arrange
    namespaces = [APP]
    # Act
    index = sr.skill_index(namespaces, reader=False)
    # Assert
    assert sr.TOOL_NAME not in index


def test_the_figure_rule_survives_the_smallest_budget():
    # Arrange
    limit = 900
    # Act
    index = _figure_index(max_chars=limit)
    # Assert
    assert "Before your first figure tool call" in index


# ---- the reader ------------------------------------------------------------


def test_the_reader_s_packages_are_this_turn_s_namespaces():
    # Arrange
    page = f"/apps/{APP}/"
    # Act
    tool = _reader(page)
    # Assert
    assert tool.parameters["properties"]["package"]["enum"] == [
        APP,
        FIGURES,
        STANDARDS,
    ]


def test_no_reader_without_a_namespace():
    # Arrange
    ctx = _ctx(PLAIN_PAGE)
    # Act
    tools = sr.skill_actions(ctx, figures=False)
    # Assert
    assert tools == []


def test_the_reader_needs_no_project_changes_nothing_and_never_confirms():
    # Arrange
    tool = _reader()
    # Act
    gates = (tool.needs_project, tool.needs_edit, tool.needs_confirmation)
    # Assert
    assert gates == (False, False, False)


def test_the_reader_is_a_hub_action_not_a_workspace_tool():
    # Arrange
    tool = _reader()
    # Act
    kind = (tool.container, tool.workspace_lint, tool.package)
    # Assert
    assert kind == (False, None, "")


def test_no_name_reads_the_skill_md():
    # Arrange
    arguments = {"package": FIGURES}
    # Act
    data = _read(arguments, result_budget=LARGE)
    # Assert
    assert data["text"] == get_skill(FIGURES)


def test_a_listed_page_is_read():
    # Arrange
    name = [n for n in _names(FIGURES) if "mcp" in n][0]
    # Act
    data = _read({"package": FIGURES, "name": name}, result_budget=LARGE)
    # Assert
    assert data["text"] == get_skill(FIGURES, name)


def test_a_nested_page_is_read():
    # Arrange
    name = [n for n in _names(STANDARDS) if "/" in n][0]
    # Act
    data = _read({"package": STANDARDS, "name": name}, result_budget=LARGE)
    # Assert
    assert data["text"] == get_skill(STANDARDS, name)


def test_a_result_names_the_package_version_it_came_from():
    # Arrange
    arguments = {"package": STANDARDS}
    # Act
    data = _read(arguments)
    # Assert
    assert data["version"] == _version(STANDARDS)


@pytest.mark.parametrize(
    "name",
    [
        "../general/SKILL",
        "/etc/passwd",
        "06_scitexification/../SKILL",
        "a\\b",
        "mcp",  # a fragment get_skill would match fuzzily
        "unlisted-page",
        3,
    ],
)
def test_only_a_listed_page_inside_the_tree_is_read(name):
    # Arrange
    arguments = {"package": STANDARDS, "name": name}
    # Act
    data = _read(arguments)
    # Assert
    assert data["ok"] is False


def test_a_package_outside_this_turn_is_refused():
    # Arrange
    arguments = {"package": "general"}
    # Act
    data = _read(arguments)
    # Assert
    assert data["ok"] is False


def _read_whole(namespace: str, name: str | None) -> list[dict]:
    parts, offset = [], 0
    while offset is not None and len(parts) < 50:
        data = _read({"package": namespace, "name": name, "offset": offset})
        parts.append(data)
        offset = data.get("next_offset")
    return parts


def test_a_long_page_comes_in_parts_that_rebuild_it():
    # Arrange
    expected = get_skill(FIGURES)
    # Act
    with override_settings(**PARTS):
        parts = _read_whole(FIGURES, None)
    # Assert
    assert (len(parts) > 1, "".join(p["text"] for p in parts)) == (True, expected)


def test_each_part_fits_one_tool_result():
    # Arrange
    budget = 600
    # Act
    with override_settings(**PARTS):
        sizes = [len(ActionResult(p).for_model()) for p in _read_whole(FIGURES, None)]
    # Assert
    assert max(sizes) <= budget


def test_a_model_with_a_large_result_budget_reads_a_page_at_once():
    # Arrange
    arguments = {"package": FIGURES}
    # Act
    data = _read(arguments, result_budget=LARGE)
    # Assert
    assert "next_offset" not in data


# ---- offered on every page with the figure tools ---------------------------


def _user():
    return User.objects.create_user(f"reader-user-{next(_users)}")


@pytest.mark.django_db
@pytest.mark.usefixtures("pane")
def test_the_reader_is_offered_on_a_plain_page_with_the_figure_tools():
    # Arrange
    co.store_catalogue(co.image_version(), TOOLS)
    ctx = ActionContext(request=None, user=_user(), page=PLAIN_PAGE)
    # Act
    found = [a for a in candidate_actions(ctx) if a.name == sr.TOOL_NAME]
    # Assert
    assert found[0].parameters["properties"]["package"]["enum"] == [
        FIGURES,
        STANDARDS,
    ]


@pytest.mark.django_db
@pytest.mark.usefixtures("pane")
def test_app_skill_read_is_gone():
    # Arrange
    ctx = ActionContext(request=None, user=_user(), page=f"/apps/{APP}/")
    # Act
    names = {a.name for a in candidate_actions(ctx)}
    # Assert
    assert "app_skill_read" not in names


def test_a_toolset_left_without_figure_tools_reads_no_figure_skill():
    # Arrange
    actions = [_reader(f"/apps/{APP}/")]
    # Act
    (kept,) = sr.offered_reader(_ctx(f"/apps/{APP}/"), actions)
    # Assert
    assert kept.parameters["properties"]["package"]["enum"] == [APP]


def test_a_toolset_without_the_reader_is_left_as_it_is():
    # Arrange
    actions = []
    # Act
    kept = sr.offered_reader(_ctx(), actions)
    # Assert
    assert kept == []


# ---- the system text -------------------------------------------------------


def test_the_system_text_carries_the_index_of_the_offered_reader():
    # Arrange
    page = {"ctx_path": PLAIN_PAGE, "ctx_title": "EEG"}
    # Act
    prompt = _build_system_prompt(
        page, None, can_act=True, skill_namespaces=[FIGURES, STANDARDS]
    )
    # Assert
    assert prompt.endswith(_figure_index())


def echo_provider(request) -> str:
    """An app's assistant_prompt provider that writes back its page."""
    return f"provider text for {request.path}"


@pytest.fixture
def provided():
    """APP registered with :func:`echo_provider` as its prompt provider."""
    register_module(
        ModuleConfig(
            name=APP,
            label="CV",
            app_name="cv_app",
            url=f"/apps/{APP}/",
            assistant_prompt=f"{__name__}.echo_provider",
        )
    )
    yield
    unregister_module(APP)


def test_a_provider_s_text_is_followed_by_the_skills_index(provided):
    # Arrange
    page = {"ctx_path": f"/apps/{APP}/"}
    namespaces = [APP, FIGURES, STANDARDS]
    # Act
    prompt = app_prompt(
        page, None, resolve_root=lambda c, u: None, skill_namespaces=namespaces
    )
    # Assert
    assert prompt == join_texts(
        f"provider text for /apps/{APP}/", sr.skill_index(namespaces)
    )


def test_an_app_page_without_the_reader_gets_its_line_and_no_tool():
    # Arrange
    page = {"ctx_path": f"/apps/{APP}/", "ctx_title": "CV"}
    # Act
    prompt = _build_system_prompt(page, None, can_act=False)
    # Assert
    assert prompt.endswith(sr.skill_index([APP], reader=False))


# EOF
