"""A figure counts only when its file is in the project after the step.

Run12 on dev (2026-12-22): ``figrecipe_plt_line`` returned ``ok`` with
``image_path: "yuko-kyujinbaairitsu-suii.png"`` while the Workspace wrote it
into the private compute home; the finish gate counted the tool's ``ok`` as
a figure made and the model told the user it was saved at the project root.
The evidence is the project's own tree (``file_changes.recorded``).

Real pieces: real users and projects, the pane's real container tools, step
runner, tree compare and turn loop, a local OpenAI-compatible provider
(scitex_way_workspace.py); the stand-in Workspace writes the figure either
into the project or, like run12, somewhere else.
"""

import json

import pytest

from apps.infra.llm_app.assistant.destinations import configured_default
from apps.infra.llm_app.assistant.step_files import in_project
from tests.apps.llm_app.scitex_way_workspace import (
    FIGURE,
    WorkspaceRunner,
    call,
    chunks,
    pane_turn,
    project_context,
    workspace_actions,
)
from tests.apps.llm_app.test_assistant_tool_turns import _GroqLike

ASK_FIGURE = "Make a figure of the results."
SAVED = "The figure is saved at fig.png."
NO_FIGURE_LINE = "Not done in this reply: no figure was made with FigRecipe."
FIGURE_CALL = {
    "spec": {"plots": [{"type": "line", "x": [0, 1], "y": [1, 2]}]},
    "output_path": "fig.png",
}


def _turn(default_destination, runner, replies):
    ctx, root = project_context()
    actions = workspace_actions(ctx, runner)
    with _GroqLike(replies) as provider:
        default_destination(provider.base)
        events = pane_turn(configured_default(), ctx, actions, ASK_FIGURE)
    return events, provider, root


def _tool_result(provider) -> dict:
    """The figure tool's result as the model read it in the next round."""
    messages = provider.requests[1]["messages"]
    return json.loads(next(m["content"] for m in messages if m["role"] == "tool"))


def _replies():
    return [
        {"content": None, "tool_calls": [call("c1", FIGURE, FIGURE_CALL)]},
        {"content": SAVED},
        {"content": SAVED},
        {"content": SAVED},
    ]


@pytest.fixture
def lost(tmp_path):
    """A Workspace that does not see the project: the figure lands here."""
    folder = tmp_path / "compute-home" / "proj" / "lab"
    folder.mkdir(parents=True)
    return WorkspaceRunner(elsewhere=folder)


@pytest.mark.django_db(transaction=True)
def test_a_figure_tool_ok_without_a_file_in_the_project_is_not_a_figure(
    way_pane, default_destination, lost
):
    # Arrange
    replies = _replies()
    # Act
    events, _provider, _root = _turn(default_destination, lost, replies)
    # Assert
    assert chunks(events) == [f"{SAVED}\n\n{NO_FIGURE_LINE}"]


@pytest.mark.django_db(transaction=True)
def test_the_model_is_told_the_reported_figure_is_not_in_the_project(
    way_pane, default_destination, lost
):
    # Arrange
    replies = _replies()
    # Act
    _events, provider, _root = _turn(default_destination, lost, replies)
    # Assert
    assert _tool_result(provider)["not_in_project"] == ["fig.png"]


@pytest.mark.django_db(transaction=True)
def test_a_figure_file_in_the_project_passes(way_pane, default_destination):
    # Arrange
    replies = _replies()
    # Act
    events, _provider, _root = _turn(default_destination, WorkspaceRunner(), replies)
    # Assert
    assert chunks(events) == [SAVED]


def test_a_path_as_the_container_sees_the_project_is_in_the_project(tmp_path):
    # Arrange
    (tmp_path / "figures").mkdir()
    (tmp_path / "figures" / "a.png").write_bytes(b"png")
    # Act
    rel = in_project(
        "/home/alice/proj/lab/figures/a.png", tmp_path, ["/home/alice/proj/lab"]
    )
    # Assert
    assert rel == "figures/a.png"


def test_a_path_outside_the_project_is_not_in_it(tmp_path):
    # Arrange
    (tmp_path / "a.png").write_bytes(b"png")
    # Act
    rel = in_project(
        "/var/lib/scitex-compute-homes/a.png", tmp_path, ["/home/alice/proj/lab"]
    )
    # Assert
    assert rel == ""


@pytest.mark.django_db(transaction=True)
def test_the_model_is_told_the_file_the_step_left_in_the_project(
    way_pane, default_destination
):
    # Arrange
    replies = _replies()
    # Act
    _events, provider, _root = _turn(default_destination, WorkspaceRunner(), replies)
    # Assert
    assert _tool_result(provider)["project_files"] == ["fig.png"]
