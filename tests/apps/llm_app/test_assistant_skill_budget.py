"""Reading a skill page does not eat the turn (assistant/skill_budget.py).

Coordinator review of the skill reader, 2026-12-22: with 8 actions per turn
and 2,400-character results, "read SKILL.md, then the MCP page" cost a small
model about five calls. So a ``skill_read`` call is outside the turn's action
limit with its own cap, a skill page comes back in one call, a destination
with a small budget (Groq's 8,000 tokens per minute) is asked for the MCP page
only, and a turn whose only calls were reads has done nothing (finish gate).

Real pieces: the pane's real turn loop, reader and container tools, the real
FigRecipe skill pages from scitex-dev, and a local OpenAI-compatible server
standing in for the AI provider.
"""

from __future__ import annotations

import json

import pytest
from django.test import override_settings
from scitex_dev.ecosystem import get_skill

from apps.infra.llm_app.assistant import skill_reader as sr
from apps.infra.llm_app.assistant.actions import ActionContext, ActionResult, run_action
from apps.infra.llm_app.assistant.app_prompt import skill_text
from apps.infra.llm_app.assistant.destinations import configured_default
from apps.infra.llm_app.assistant.finish_gate import FinishGate
from apps.infra.llm_app.assistant.reply_check import NO_TOOL_CLAIM
from apps.infra.llm_app.assistant.skill_budget import small_budget
from tests.apps.llm_app.scitex_way_workspace import (
    FIGURE,
    WorkspaceRunner,
    call,
    pane_turn,
    project_context,
    workspace_actions,
)
from tests.apps.llm_app.test_assistant_tool_turns import _GroqLike

FIGURES = "figrecipe"
MCP_PAGE = "12_mcp-tools"
SPEC = {
    "spec": {"plots": [{"type": "line", "x": [0, 1], "y": [1, 2]}]},
    "output_path": "fig.png",
}
READ_INDEX = {"package": FIGURES}
READ_MCP = {"package": FIGURES, "name": MCP_PAGE}
#: The compact index on a small budget (it was 2,733 characters with the
#: page list; measured 795).
COMPACT_INDEX_CHARS = 1_000


def _ctx(**kwargs) -> ActionContext:
    return ActionContext(request=None, user=None, page="/apps/seri/", **kwargs)


def _reader():
    (tool,) = sr.skill_actions(_ctx(), figures=True)
    return tool


def _turn(default_destination, replies, prompt="Make a figure of the results."):
    """One pane turn with the reader and the container tools: (provider)."""
    ctx, _root = project_context()
    actions = [*sr.skill_actions(ctx, figures=True)]
    actions += workspace_actions(ctx, WorkspaceRunner())
    with _GroqLike(replies) as provider:
        default_destination(provider.base)
        pane_turn(configured_default(), ctx, actions, prompt)
    return provider


def _tool_results(request) -> list[dict]:
    return [
        json.loads(m["content"]) for m in request["messages"] if m["role"] == "tool"
    ]


def _reads(*arguments) -> dict:
    calls = [call(f"r{i}", sr.TOOL_NAME, a) for i, a in enumerate(arguments)]
    return {"content": None, "tool_calls": calls}


# ---- outside the turn's action limit, with a cap of its own ----------------


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_ASSISTANT_MAX_STEPS=1)
def test_skill_reads_do_not_use_the_turns_action_limit(way_pane, default_destination):
    # Arrange
    replies = [
        _reads(READ_INDEX, READ_MCP),
        {"content": None, "tool_calls": [call("f1", FIGURE, SPEC)]},
        {"content": "The figure is saved."},
    ]
    # Act
    provider = _turn(default_destination, replies)
    # Assert
    assert "step limit" not in json.dumps(_tool_results(provider.requests[-1]))


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_ASSISTANT_SKILL_READS_PER_TURN=1)
def test_a_read_past_the_cap_says_to_go_on_with_the_task(way_pane, default_destination):
    # Arrange
    replies = [_reads(READ_INDEX, READ_MCP), {"content": "Here is the plan."}]
    # Act
    provider = _turn(default_destination, replies)
    # Assert
    assert "Go on with the task" in _tool_results(provider.requests[-1])[-1]["error"]


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_ASSISTANT_SKILL_READS_PER_TURN=1)
def test_a_read_past_the_cap_reads_nothing(way_pane, default_destination):
    # Arrange
    replies = [_reads(READ_INDEX, READ_MCP), {"content": "Here is the plan."}]
    # Act
    provider = _turn(default_destination, replies)
    # Assert
    assert "text" not in _tool_results(provider.requests[-1])[-1]


# ---- a skill page in one call ----------------------------------------------


@pytest.mark.parametrize("name", [None, MCP_PAGE])
def test_a_figrecipe_page_comes_whole_in_one_call_on_the_default_budget(name):
    # Arrange
    arguments = {"package": FIGURES, "name": name}
    # Act
    data = run_action(_reader(), _ctx(), arguments).data
    # Assert
    assert data["text"] == get_skill(FIGURES, name)


def test_the_page_is_not_cut_by_the_destinations_result_budget():
    # Arrange
    result = run_action(_reader(), _ctx(), READ_INDEX)
    # Act
    text = json.loads(result.for_model(2_400))["text"]
    # Assert
    assert text == get_skill(FIGURES)


def test_a_known_context_bounds_the_pages_allowance():
    # Arrange
    ctx = _ctx(context_tokens=3_000)
    # Act
    data = run_action(_reader(), ctx, READ_INDEX).data
    # Assert
    assert "next_offset" in data


def test_an_ordinary_result_keeps_the_destinations_budget():
    # Arrange
    result = ActionResult({"ok": True, "text": "x" * 10_000})
    # Act
    size = len(result.for_model(2_400))
    # Assert
    assert size <= 2_400


# ---- a small budget: the MCP page only -------------------------------------


def test_the_default_destination_has_a_small_budget(default_destination):
    # Arrange
    default_destination("http://127.0.0.1:9/v1")
    # Act
    small = small_budget(configured_default())
    # Assert
    assert small is True


def test_on_a_small_budget_the_figure_rule_asks_for_the_mcp_page_only():
    # Arrange
    namespaces = list(sr.FIGURE_NAMESPACES)
    # Act
    text = skill_text({}, namespaces=namespaces, compact=True)
    # Assert
    assert f"read the {FIGURES} MCP page {MCP_PAGE} with" in text


def test_on_a_small_budget_the_figure_rule_does_not_ask_for_skill_md():
    # Arrange
    namespaces = list(sr.FIGURE_NAMESPACES)
    # Act
    text = skill_text({}, namespaces=namespaces, compact=True)
    # Assert
    assert f"read the {FIGURES} SKILL.md" not in text


def test_the_compact_index_is_small():
    # Arrange
    namespaces = list(sr.FIGURE_NAMESPACES)
    # Act
    text = skill_text({}, namespaces=namespaces, compact=True)
    # Assert
    assert len(text) <= COMPACT_INDEX_CHARS


# ---- the finish gate: a read is not a tool behind "done" -------------------


def test_a_turn_that_only_read_skills_has_called_no_tool():
    # Arrange
    reader = _reader()
    gate = FinishGate([], [reader])
    gate.saw(reader, run_action(reader, _ctx(), READ_INDEX), "ok")
    # Act
    unmet = gate.unmet("Done.")
    # Assert
    assert NO_TOOL_CLAIM in unmet


@pytest.mark.django_db(transaction=True)
def test_a_done_claim_after_reads_only_is_refused_in_the_turn(
    way_pane, default_destination
):
    # Arrange
    replies = [_reads(READ_MCP), {"content": "Done."}, {"content": "Done."}]
    # Act
    provider = _turn(default_destination, replies, "Rename the results folder.")
    # Assert
    assert any(
        m["role"] == "system" and m["content"].startswith("FINISH REFUSED")
        for m in provider.requests[-1]["messages"]
    )


# EOF
