"""A figure FigRecipe warns about is not passed off as fine.

FigRecipe (0.55) returns ``warnings`` with a figure. The finish gate asks the
model about them once; what stays is said under the reply. The real pane turn
and gate, with the Workspace stand-in of scitex_way_workspace.py answering as
FigRecipe does.
"""

from __future__ import annotations

import json

import pytest

from apps.infra.llm_app.assistant import container_operations as co
from apps.infra.llm_app.assistant.destinations import configured_default
from tests.apps.llm_app.scitex_way_workspace import (  # noqa: F401
    FIGURE,
    WorkspaceRunner,
    call,
    chunks,
    pane_turn,
    project_context,
    way_pane,
    workspace_actions,
)
from tests.apps.llm_app.test_assistant_tool_turns import _GroqLike

pytestmark = pytest.mark.django_db(transaction=True)

CUT_AXIS = {
    "code": "bar_axis_not_zero",
    "message": "The y axis starts at 1.0, not 0: bar lengths overstate the differences.",
}
CUT_AXIS_LINE = (
    "About the figure: the bars' axis does not start at 0, so differences look "
    "larger than they are."
)
SAVED = "The figure is saved."
SPEC = {"spec": {"plots": [{"type": "bar"}]}, "output_path": "fig.png"}


class WarningRunner(WorkspaceRunner):
    """Its figures come with *warnings*: one list per figure call, in order."""

    def __init__(self, *warnings):
        super().__init__()
        self.warnings = list(warnings)

    def _tool(self, arguments, root):
        answer = super()._tool(arguments, root)
        payload = json.loads(answer["stdout"].removeprefix(co.MARK))
        report = json.loads(payload["content"][0])
        found = self.warnings.pop(0)
        if found is not None:
            report["warnings"] = found
        payload["content"] = [json.dumps(report)]
        return {**answer, "stdout": co.MARK + json.dumps(payload)}


def _figure(call_id="c1", **changed):
    arguments = {**SPEC, **changed}
    return {"content": None, "tool_calls": [call(call_id, FIGURE, arguments)]}


def _turn(default_destination, replies, *warnings):
    ctx, _root = project_context()
    actions = workspace_actions(ctx, WarningRunner(*warnings))
    with _GroqLike(replies) as provider:
        default_destination(provider.base)
        events = pane_turn(configured_default(), ctx, actions, "Make a bar chart.")
    return events, provider


def _refusals(provider) -> list[str]:
    return [
        m["content"]
        for m in provider.requests[-1]["messages"]
        if m["role"] == "system" and m["content"].startswith("FINISH REFUSED")
    ]


def test_the_model_is_told_what_is_wrong_with_its_figure(way_pane, default_destination):
    # Arrange
    replies = [_figure(), {"content": SAVED}, {"content": SAVED}]
    # Act
    _events, provider = _turn(default_destination, replies, [CUT_AXIS])
    # Assert
    assert f"fig.png: {CUT_AXIS['message']}" in _refusals(provider)[0]


def test_a_figure_drawn_again_without_the_problem_is_fine(
    way_pane, default_destination
):
    # Arrange
    replies = [_figure(), {"content": SAVED}, _figure("c2"), {"content": SAVED}]
    # Act
    events, _provider = _turn(default_destination, replies, [CUT_AXIS], [])
    # Assert
    assert chunks(events) == [SAVED]


def test_a_problem_that_stays_is_said_under_the_reply(way_pane, default_destination):
    # Arrange
    replies = [_figure(), {"content": SAVED}, {"content": SAVED}]
    # Act
    events, _provider = _turn(default_destination, replies, [CUT_AXIS])
    # Assert
    assert chunks(events) == [f"{SAVED}\n\n{CUT_AXIS_LINE}"]


def test_the_model_is_asked_once(way_pane, default_destination):
    # Arrange
    replies = [_figure(), {"content": SAVED}, {"content": SAVED}, {"content": SAVED}]
    # Act
    _events, provider = _turn(default_destination, replies, [CUT_AXIS])
    # Assert
    assert len(_refusals(provider)) == 1


@pytest.mark.parametrize("warnings", [[], None], ids=["none found", "older FigRecipe"])
def test_a_figure_without_warnings_is_shown_at_once(
    warnings, way_pane, default_destination
):
    # Arrange
    replies = [_figure(), {"content": SAVED}]
    # Act
    events, _provider = _turn(default_destination, replies, warnings)
    # Assert
    assert chunks(events) == [SAVED]


def test_a_new_code_reaches_the_model_and_breaks_nothing(way_pane, default_destination):
    # Arrange
    new = {"code": "code_of_a_later_release", "message": "Something new."}
    replies = [_figure(), {"content": SAVED}, {"content": SAVED}]
    # Act
    events, provider = _turn(default_destination, replies, [new])
    # Assert
    assert (chunks(events), "Something new." in _refusals(provider)[0]) == (
        [SAVED],
        True,
    )


def test_every_code_figrecipe_has_is_explained_to_the_user():
    # Arrange
    module = pytest.importorskip("figrecipe._quality._figure_warnings")
    from apps.infra.llm_app.assistant.finish_gate import _FIGURE_WARNING_LINES

    # Act
    missing = set(module.CODES) - set(_FIGURE_WARNING_LINES)
    # Assert
    assert missing == set()
