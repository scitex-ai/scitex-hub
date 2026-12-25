"""Code that is not the SciTeX way does not run; the code a tool wrote is linted.

Operator, 2026-12-22 (uids 3492/3495): the pane's agent uses SciTeX tools the
way the paper-scitex-clew capsule makes its agents, whose blocking hooks and
lint feedback (「完了の前のフックで…リントの結果をフィードバックで返す」) worked
where passive skills changed nothing.

Real pieces: real users and projects, the pane's real container tools, run
path, tree compare and step runner, the package's own linter in process (the
pre-call block) and the real ``scitex-dev`` executable run as a subprocess in
the project's folder (the lint), and a local OpenAI-compatible server standing
in for the AI provider. The Workspace is ``WorkspaceRunner``
(scitex_way_workspace.py).
"""

import json

import pytest

from apps.infra.llm_app.assistant.destinations import configured_default
from apps.infra.llm_app.assistant.scitex_way import (
    SCITEX_WAY,
    SCITEX_WAY_BLOCK,
    refusal,
)
from apps.infra.llm_app.assistant.step_runner import StepRun
from apps.infra.llm_app.models import AssistantStep
from tests.apps.llm_app.scitex_way_workspace import (
    FIGURE,
    TEMPLATES,
    WRITE,
    WorkspaceRunner,
    call,
    pane_turn,
    project_context,
    workspace_actions,
)
from tests.apps.llm_app.test_assistant_tool_turns import _GroqLike

pytestmark = pytest.mark.django_db(transaction=True)

RAW = {"path": "scripts/plot.py", "code": TEMPLATES["matplotlib"]}
CLEAN = {"path": "scripts/plot.py", "code": TEMPLATES["figrecipe"]}


def _by_name(actions) -> dict:
    return {a.name: a for a in actions}


def _blocked_turn(default_destination):
    """A turn whose model calls the write tool with raw matplotlib code."""
    runner = WorkspaceRunner()
    ctx, root = project_context()
    actions = workspace_actions(ctx, runner)
    replies = [
        {"content": None, "tool_calls": [call("c1", WRITE, RAW)]},
        {"content": "I could not run it."},
    ]
    with _GroqLike(replies) as provider:
        default_destination(provider.base)
        pane_turn(configured_default(), ctx, actions, "Tidy up my script.")
    return runner, ctx, root, provider


# --- the pre-call block -------------------------------------------------------


def test_matplotlib_code_is_refused_and_writes_nothing(way_pane, default_destination):
    # Arrange
    configure = default_destination

    # Act
    _runner, _ctx, root, _provider = _blocked_turn(configure)

    # Assert
    assert not (root / "scripts" / "plot.py").exists()


def test_matplotlib_code_never_reaches_the_workspace(way_pane, default_destination):
    # Arrange
    configure = default_destination

    # Act
    runner, _ctx, _root, _provider = _blocked_turn(configure)

    # Assert
    assert runner.calls == []


def test_the_refused_call_is_logged_as_a_check_step(way_pane, default_destination):
    # Arrange
    configure = default_destination

    # Act
    _runner, ctx, _root, _provider = _blocked_turn(configure)

    # Assert
    logged = AssistantStep.objects.filter(
        user=ctx.user, kind=AssistantStep.KIND_CHECK, name=SCITEX_WAY_BLOCK
    ).values_list("status", flat=True)
    assert list(logged) == ["refused"]


def test_the_model_is_told_the_scitex_way_and_the_figure_tools(
    way_pane, default_destination
):
    # Arrange
    configure = default_destination

    # Act
    _runner, _ctx, _root, provider = _blocked_turn(configure)

    # Assert
    tool_reply = [m for m in provider.requests[1]["messages"] if m["role"] == "tool"]
    error = json.loads(tool_reply[0]["content"])["error"]
    assert SCITEX_WAY in error and f"Figure tools offered now: {FIGURE}." in error


@pytest.mark.parametrize(
    "code",
    [
        "import seaborn as sns\nsns.lineplot(x=[1], y=[2])\n",
        "fig.savefig('a.png')\n",
        "plt.plot([1, 2])\n",
        "from matplotlib import pyplot as plt\n",
    ],
)
def test_each_raw_figure_route_is_refused(way_pane, code):
    # Arrange
    ctx, _root = project_context()
    actions = workspace_actions(ctx, WorkspaceRunner())

    # Act
    blocked = refusal(_by_name(actions)[WRITE], {"code": code}, actions)

    # Assert
    assert blocked is not None


def test_figrecipe_code_passes_the_block(way_pane):
    # Arrange
    ctx, _root = project_context()
    actions = workspace_actions(ctx, WorkspaceRunner())

    # Act
    blocked = refusal(_by_name(actions)[WRITE], CLEAN, actions)

    # Assert
    assert blocked is None


def test_figrecipe_code_runs_in_the_workspace(way_pane, default_destination):
    # Arrange
    runner = WorkspaceRunner()
    ctx, root = project_context()
    actions = workspace_actions(ctx, runner)
    replies = [
        {"content": None, "tool_calls": [call("c1", WRITE, CLEAN)]},
        {"content": "Wrote scripts/plot.py."},
    ]

    # Act
    with _GroqLike(replies) as provider:
        default_destination(provider.base)
        pane_turn(configured_default(), ctx, actions, "Tidy up my script.")

    # Assert
    assert (root / "scripts" / "plot.py").read_text() == TEMPLATES["figrecipe"]


# --- lint feedback ------------------------------------------------------------


def _written(template: str, runner: WorkspaceRunner | None = None):
    """The result of the write tool writing *template* (no code in its arguments)."""
    ctx, _root = project_context()
    action = _by_name(workspace_actions(ctx, runner or WorkspaceRunner()))[WRITE]
    return StepRun(
        action, ctx, {"path": "scripts/plot.py", "template": template}
    ).work()


def test_code_with_a_matplotlib_import_gets_its_findings_appended(way_pane):
    # Arrange
    template = "matplotlib"

    # Act
    result = _written(template)

    # Assert
    # Which way it recommends is scitex-dev's to say, and changed with 0.74.
    assert any(
        line.startswith("scripts/plot.py:1 STX-I001 Use ")
        and line.endswith("instead of importing matplotlib.pyplot directly")
        for line in result.data["scitex_lint"]
    )


def test_the_findings_reach_the_model_with_the_result(way_pane):
    # Arrange
    template = "matplotlib"

    # Act
    result = _written(template)

    # Assert
    assert "STX-I001" in result.for_model()


def test_clean_code_gets_no_lint_lines(way_pane):
    # Arrange
    template = "figrecipe"

    # Act
    result = _written(template)

    # Assert
    assert "scitex_lint" not in result.data


def test_the_lint_runs_through_the_tools_own_runner(way_pane):
    # Arrange
    runner = WorkspaceRunner()

    # Act
    _written("figrecipe", runner)

    # Assert
    assert [c for c in runner.calls if c not in runner.tool_calls] != []


def test_a_linter_missing_in_the_workspace_is_said_in_one_line(way_pane):
    # Arrange: an interpreter with no scitex-dev beside it or on PATH.
    runner = WorkspaceRunner(python="/usr/bin/python3", env={"PATH": "/nonexistent"})

    # Act
    result = _written("matplotlib", runner)

    # Assert
    assert result.data["scitex_lint"] == [
        "SciTeX lint could not run where the tool ran: scitex-dev is not "
        "installed in this image."
    ]


# EOF
