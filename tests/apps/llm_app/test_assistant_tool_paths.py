"""A container tool's path arguments must stay in the project.

Run13 on dev (2026-12-22): the model asked ``figrecipe_plt_plot`` for
``output_path: "figures/…png"``. A relative path is the project's own (the
client runs in the project's folder); a path that climbs out (``..``), starts
at a home (``~``) or is absolute outside the project would let a tool write
anywhere the Workspace can, so the pane does not run the tool and tells the
model which argument to change.

Real pieces: real users and projects, the pane's real container tools and
their run path, the Workspace stand-in of the SciTeX-way tests.
"""

import pytest

from tests.apps.llm_app.scitex_way_workspace import (
    FIGURE,
    WorkspaceRunner,
    project_context,
    workspace_actions,
)

SPEC = {"plots": [{"type": "line", "x": [0, 1], "y": [1, 2]}]}
DIRS = ["/home/alice/proj/lab"]


def _relative(path):
    from apps.infra.llm_app.assistant.tool_paths import project_relative

    return project_relative(path, DIRS)


def _run(output_path, runner=None):
    ctx, root = project_context()
    runner = runner or WorkspaceRunner()
    figure = next(a for a in workspace_actions(ctx, runner) if a.name == FIGURE)
    path = output_path(root) if callable(output_path) else output_path
    return figure.run(ctx, {"spec": SPEC, "output_path": path}), runner, root


def test_a_relative_path_is_the_projects():
    # Arrange
    path = "figures/a.png"
    # Act
    rel = _relative(path)
    # Assert
    assert rel == "figures/a.png"


def test_a_path_as_the_container_sees_the_project_is_the_projects():
    # Arrange
    path = "/home/alice/proj/lab/figures/a.png"
    # Act
    rel = _relative(path)
    # Assert
    assert rel == "figures/a.png"


def test_a_path_that_climbs_out_is_not_the_projects():
    # Arrange
    path = "figures/../../b.png"
    # Act
    rel = _relative(path)
    # Assert
    assert rel is None


def test_an_absolute_path_elsewhere_is_not_the_projects():
    # Arrange
    path = "/home/alice/proj/other/a.png"
    # Act
    rel = _relative(path)
    # Assert
    assert rel is None


def test_a_home_path_is_not_the_projects():
    # Arrange
    path = "~/a.png"
    # Act
    rel = _relative(path)
    # Assert
    assert rel is None


@pytest.mark.django_db(transaction=True)
def test_a_tool_asked_to_write_outside_the_project_is_not_run(way_pane):
    # Arrange
    outside = "../escape.png"
    # Act
    _result, runner, _root = _run(outside)
    # Assert
    assert runner.tool_calls == []


@pytest.mark.django_db(transaction=True)
def test_the_model_is_told_which_argument_leaves_the_project(way_pane):
    # Arrange
    outside = "/etc/escape.png"
    # Act
    result, _runner, _root = _run(outside)
    # Assert
    assert "output_path='/etc/escape.png'" in result.data["error"]


@pytest.mark.django_db(transaction=True)
def test_a_tool_asked_to_write_outside_the_project_fails(way_pane):
    # Arrange
    outside = "../escape.png"
    # Act
    result, _runner, _root = _run(outside)
    # Assert
    assert result.data["ok"] is False


@pytest.mark.django_db(transaction=True)
def test_a_path_in_a_new_project_folder_is_run(way_pane):
    # Arrange
    inside = "figures/a.png"
    # Act
    _result, _runner, root = _run(inside)
    # Assert
    assert (root / "figures" / "a.png").is_file()


@pytest.mark.django_db(transaction=True)
def test_an_absolute_path_inside_the_project_is_run(way_pane):
    # Arrange
    inside = lambda root: f"{root}/figures/a.png"  # noqa: E731
    # Act
    result, _runner, _root = _run(inside)
    # Assert
    assert result.data["ok"] is True
