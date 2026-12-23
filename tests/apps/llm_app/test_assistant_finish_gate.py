"""The finish gate: a reply that does not meet its checks is not shown as is.

Operator, 2026-12-22 (uids 3492/3495): 「完了の前のフックで…」. A figure
request answered without a FigRecipe output, or code left with SciTeX lint
findings, is refused: the SAME model is asked again with the reason, at most
``SCITEX_HUB_ASSISTANT_FINISH_GATE_ROUNDS`` times, then the reply is shown
with an honest line saying what is unmet. No other model is called.

Real pieces: real users and projects, the pane's real container tools and
turn loop, the real ``scitex-dev`` linter, and a local OpenAI-compatible
server standing in for the AI provider (scitex_way_workspace.py).
"""

import pytest
from django.test import Client, override_settings

from apps.infra.llm_app.assistant.actions import ActionResult
from apps.infra.llm_app.assistant.destinations import configured_default
from apps.infra.llm_app.assistant.finish_gate import (
    FINISH_GATE,
    NO_FIGURE,
    FinishGate,
    asks_for_figure,
)
from apps.infra.llm_app.assistant.reply_check import not_japanese
from apps.infra.llm_app.models import AssistantStep
from tests.apps.llm_app.scitex_way_workspace import (
    FIGURE,
    WRITE,
    WorkspaceRunner,
    call,
    chunks,
    pane_turn,
    project_context,
    workspace_actions,
)
from tests.apps.llm_app.test_assistant_app_operations import (
    GENERATE,
    _send,
    _user_project,
)
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import _Provider
from tests.apps.llm_app.test_assistant_tool_turns import _GroqLike

pytestmark = pytest.mark.django_db(transaction=True)

ASK_FIGURE = "Make a figure of the results."
TEXT_ONLY = "Here is how the figure would look: a rising line."
NO_FIGURE_LINE = "Not done in this reply: no figure was made with FigRecipe."
SPEC = {
    "spec": {"plots": [{"type": "line", "x": [0, 1], "y": [1, 2]}]},
    "output_path": "fig.png",
}


def _turn(default_destination, replies, prompt=ASK_FIGURE, *, tools=True):
    """One pane turn on the user's project: (events, provider, ctx)."""
    ctx, _root = project_context()
    actions = workspace_actions(ctx, WorkspaceRunner()) if tools else []
    with _GroqLike(replies) as provider:
        default_destination(provider.base)
        events = pane_turn(configured_default(), ctx, actions, prompt)
    return events, provider, ctx


def _refusals(request) -> list[str]:
    return [
        m["content"]
        for m in request["messages"]
        if m["role"] == "system" and m["content"].startswith("FINISH REFUSED")
    ]


def _gate_steps(ctx) -> list[str]:
    rows = AssistantStep.objects.filter(
        user=ctx.user, kind=AssistantStep.KIND_CHECK, name=FINISH_GATE
    )
    return list(rows.order_by("pk").values_list("status", flat=True))


# --- a figure request answered with text only ----------------------------------


@override_settings(SCITEX_HUB_ASSISTANT_FINISH_GATE_ROUNDS=1)
def test_a_text_only_figure_reply_is_sent_back_once(way_pane, default_destination):
    # Arrange
    replies = [{"content": TEXT_ONLY}, {"content": TEXT_ONLY}]

    # Act
    _events, provider, _ctx = _turn(default_destination, replies)

    # Assert
    assert len(_refusals(provider.requests[-1])) == 1


@override_settings(SCITEX_HUB_ASSISTANT_FINISH_GATE_ROUNDS=1)
def test_the_continuation_goes_to_the_same_model(way_pane, default_destination):
    # Arrange
    replies = [{"content": TEXT_ONLY}, {"content": TEXT_ONLY}]

    # Act
    _events, provider, _ctx = _turn(default_destination, replies)

    # Assert
    assert {r["model"] for r in provider.requests} == {"default-model"}


@override_settings(SCITEX_HUB_ASSISTANT_FINISH_GATE_ROUNDS=1)
def test_after_the_cap_the_reply_carries_the_honest_line(way_pane, default_destination):
    # Arrange
    replies = [{"content": TEXT_ONLY}, {"content": TEXT_ONLY}]

    # Act
    events, _provider, _ctx = _turn(default_destination, replies)

    # Assert
    assert chunks(events) == [f"{TEXT_ONLY}\n\n{NO_FIGURE_LINE}"]


@override_settings(SCITEX_HUB_ASSISTANT_FINISH_GATE_ROUNDS=1)
def test_each_refusal_and_the_unmet_end_are_logged(way_pane, default_destination):
    # Arrange
    replies = [{"content": TEXT_ONLY}, {"content": TEXT_ONLY}]

    # Act
    _events, _provider, ctx = _turn(default_destination, replies)

    # Assert
    assert _gate_steps(ctx) == ["refused", "unmet"]


def test_the_default_cap_refuses_twice(way_pane, default_destination):
    # Arrange
    replies = [{"content": TEXT_ONLY}] * 3

    # Act
    _events, provider, _ctx = _turn(default_destination, replies)

    # Assert
    assert len(provider.requests) == 3


def test_a_refused_reply_fixed_with_a_figure_tool_is_shown(
    way_pane, default_destination
):
    # Arrange
    replies = [
        {"content": TEXT_ONLY},
        {"content": None, "tool_calls": [call("c1", FIGURE, SPEC)]},
        {"content": "The figure is saved."},
    ]

    # Act
    events, _provider, _ctx = _turn(default_destination, replies)

    # Assert
    assert chunks(events) == ["The figure is saved."]


# --- what passes untouched -------------------------------------------------------


def test_a_figure_request_that_called_figrecipe_passes(way_pane, default_destination):
    # Arrange
    replies = [
        {"content": None, "tool_calls": [call("c1", FIGURE, SPEC)]},
        {"content": "The figure is saved."},
    ]

    # Act
    events, _provider, _ctx = _turn(default_destination, replies)

    # Assert
    assert chunks(events) == ["The figure is saved."]


def test_a_non_figure_question_is_untouched(way_pane, default_destination):
    # Arrange
    answer = "The project has two scripts."
    replies = [{"content": answer}]

    # Act
    events, _provider, _ctx = _turn(
        default_destination, replies, "What is in this project?"
    )

    # Assert
    assert chunks(events) == [answer]


def test_a_turn_without_tools_is_untouched(way_pane, default_destination):
    # Arrange
    replies = [{"content": TEXT_ONLY}]

    # Act
    events, _provider, _ctx = _turn(default_destination, replies, tools=False)

    # Assert
    assert chunks(events) == [TEXT_ONLY]


def test_a_hub_app_figure_operation_satisfies_a_figure_request(
    demo_app, default_destination
):
    # Arrange: the demo app's own figures.generate (a Hub app operation).
    user, _project, _root = _user_project(demo_app, "gate-app-figure")
    replies = [
        {"content": None, "tool_calls": [call("c1", GENERATE, {"title": "CPI"})]},
        {"content": "Figure generated."},
    ]
    with _Provider(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        events = _send(
            client, "Make a figure of this month's CPI", "gate-app-figure/survey"
        )

    # Assert
    assert [e["text"] for e in events if e["type"] == "chunk"] == ["Figure generated."]


def test_raw_plt_code_without_figrecipe_still_fails_a_figure_request(
    way_pane, default_destination
):
    # Arrange: the code is refused before it runs; the model then answers in text.
    raw = {"path": "scripts/plot.py", "code": "plt.plot([1, 2])\n"}
    replies = [
        {"content": None, "tool_calls": [call("c1", WRITE, raw)]},
        *[{"content": TEXT_ONLY}] * 3,
    ]

    # Act
    events, _provider, _ctx = _turn(default_destination, replies)

    # Assert
    assert chunks(events) == [f"{TEXT_ONLY}\n\n{NO_FIGURE_LINE}"]


# --- lint findings left behind ---------------------------------------------------


def test_code_left_with_lint_findings_is_refused(way_pane, default_destination):
    # Arrange: the tool's own template is raw matplotlib (no code in the call).
    write = {"path": "scripts/plot.py", "template": "matplotlib"}
    replies = [
        {"content": None, "tool_calls": [call("c1", WRITE, write)]},
        {"content": "Wrote the script."},
        {"content": "Wrote the script."},
        {"content": "Wrote the script."},
    ]

    # Act
    _events, provider, _ctx = _turn(
        default_destination, replies, "Write a script that sums the data."
    )

    # Assert
    assert "scripts/plot.py:1 STX-I001" in _refusals(provider.requests[-1])[0]


def test_code_rewritten_clean_clears_its_findings(way_pane, default_destination):
    # Arrange
    raw = {"path": "scripts/plot.py", "template": "matplotlib"}
    clean = {"path": "scripts/plot.py", "template": "figrecipe"}
    replies = [
        {"content": None, "tool_calls": [call("c1", WRITE, raw)]},
        {"content": "Wrote the script."},
        {"content": None, "tool_calls": [call("c2", WRITE, clean)]},
        {"content": "Rewrote it with FigRecipe."},
    ]

    # Act
    events, _provider, _ctx = _turn(
        default_destination, replies, "Write a script that sums the data."
    )

    # Assert
    assert chunks(events) == ["Rewrote it with FigRecipe."]


@pytest.mark.parametrize(
    "text",
    [
        "Make a figure of the results",
        "plot the accuracy over epochs",
        "create a bar chart",
        "結果の図を作って",
        "散布図を作成してください",
        "グラフにして",
        "このデータを可視化して",
    ],
)
def test_a_request_to_make_a_figure_is_recognised(text):
    # Arrange
    message = text

    # Act
    found = asks_for_figure(message)

    # Assert
    assert found is True


@pytest.mark.parametrize(
    "text",
    [
        "add the figure to the manuscript",
        "can you figure out why it fails",
        "図を挿入して",
        "この意図を作って説明して",
        "地図を開いて",
    ],
)
def test_a_message_that_asks_for_no_new_figure_is_not(text):
    # Arrange
    message = text

    # Act
    found = asks_for_figure(message)

    # Assert
    assert found is False


# --- Chinese characters in a reply to a Japanese question ----------------------

ASK_JA = "消費者物価指数はどうでしたか。"
MIXED = "指数は这样です：101.2"
CLEAN = "指数は次のとおりです：101.2"


def test_a_reply_with_chinese_characters_is_written_again(
    way_pane, default_destination
):
    # Arrange
    replies = [{"content": MIXED}, {"content": CLEAN}]

    # Act
    events, _provider, _ctx = _turn(default_destination, replies, ASK_JA)

    # Assert
    assert [e["text"] for e in events if e["type"] == "chunk"] == [CLEAN]


def test_the_model_is_told_which_characters(way_pane, default_destination):
    # Arrange
    replies = [{"content": MIXED}, {"content": CLEAN}]

    # Act
    _events, provider, _ctx = _turn(default_destination, replies, ASK_JA)

    # Assert
    assert "(这样)" in _refusals(provider.requests[-1])[0]


def test_it_is_asked_for_once_and_then_shown_as_it_is(way_pane, default_destination):
    # Arrange
    replies = [{"content": MIXED}, {"content": MIXED}, {"content": CLEAN}]

    # Act
    events, _provider, _ctx = _turn(default_destination, replies, ASK_JA)

    # Assert
    assert [e["text"] for e in events if e["type"] == "chunk"] == [MIXED]


@pytest.mark.parametrize(
    "prompt",
    ["What does 这样 mean, and what is the index?", "「这样」とはどういう意味ですか。"],
    ids=["not a Japanese question", "the user's own characters"],
)
def test_chinese_that_belongs_there_is_left_alone(
    prompt, way_pane, default_destination
):
    # Arrange
    replies = [{"content": MIXED}, {"content": CLEAN}]

    # Act
    events, _provider, _ctx = _turn(default_destination, replies, prompt)

    # Assert
    assert [e["text"] for e in events if e["type"] == "chunk"] == [MIXED]


def test_characters_from_a_tool_result_may_be_repeated():
    # Arrange
    gate = FinishGate([{"role": "user", "content": ASK_JA}], [])
    result = ActionResult({"ok": True, "author": "张这样"})

    # Act
    gate.saw(None, result, "ok")

    # Assert
    assert gate.unmet(MIXED) == []


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("就业地別と图だけ", ["业", "图"]),
        ("データを探し始める까요？", ["까", "요"]),
        ("ㅋㅋと書かれていました", ["ㅋ"]),
        ("髙橋さんと山﨑さんの図は別紙です", []),
        ("直方体の辺々を比較した", []),
        ("", []),
    ],
)
def test_not_japanese_characters(text, found):
    # Arrange
    reply = text

    # Act
    characters = not_japanese(reply)

    # Assert
    assert characters == found


def test_the_model_is_told_that_nobody_saw_the_refused_reply():
    # Arrange
    gate = FinishGate([{"role": "user", "content": "Make a figure of a.csv"}], [])
    # Act
    message = gate.continuation("Done.", [NO_FIGURE])[-1]["content"]
    # Assert
    assert "The user has not seen the refused reply" in message


# EOF
