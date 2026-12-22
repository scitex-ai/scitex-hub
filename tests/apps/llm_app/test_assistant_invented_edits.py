"""An edit the AI only talks about is not shown as one.

Dev, 2026-12-23: with the pane's step lines in the history, a model answered
two requests with "I edited it (new version v4)", called no tool, and wrote
step lines of its own.
"""

import pytest

from apps.infra.llm_app.assistant.actions import ActionResult, AssistantAction
from apps.infra.llm_app.assistant.finish_gate import FinishGate
from apps.infra.llm_app.assistant.reply_check import (
    EMPTY_REPLY,
    NO_CHANGE_MADE,
    NO_TOOL_CLAIM,
    NO_TOOL_EDIT,
    UNKNOWN_VERSION,
    without_step_lines,
)
from apps.infra.llm_app.views.chat_prompt import _history_messages

STEPS = "記事を直す（文・並び・外す項目） · done 0.1 s 記事を直す · failed 0.1 s 記事を直す · done 4.4 s"
FIRST = f"短くして直しました（新しい版は v4）。数値は元の根拠とそのまま合っています。\n{STEPS}"
SECOND = f"書き直しました（新しい版は v5）。新車販売台数は3,635台でした。\n{STEPS}"
PASTED = "直しました：「大型小売店の販売額は、前の年より増えました。」"


def _gate(*, called=False):
    return FinishGate([{"role": "user", "content": "文を短くして"}], [], called=called)


@pytest.mark.guards(defect="the AI reported edits it never made")
@pytest.mark.parametrize(
    "text",
    [
        FIRST,
        SECOND,
        "短くして直しました（新しい版は v4）。",
        "並べ替えました。新しい版はv12です。",
        f"こちらです。\n{STEPS}",
        "The figure is ready.\nDraw the figure · failed 0.1 s",
        # Reached the reader on 2026-12-23, 07:00: no verb of the list then.
        "並べ替えができました（新しい版は v15、v14 は残っています）。",
        "ご希望どおりです。最新の版は v15 です。",
        "順番を入れ替えて、v15 として保存しました。",
        "It is at the top now (new version: v15).",
    ],
)
def test_an_invented_edit_is_a_false_claim(text):
    # Arrange
    gate = _gate()
    # Act
    unmet = gate.unmet(text)
    # Assert
    assert unmet == [NO_TOOL_CLAIM]


@pytest.mark.parametrize("text", ["短くして直しました。", PASTED])
def test_a_turn_that_ran_a_tool_may_say_so(text):
    # Arrange
    gate = _gate(called=True)
    # Act
    unmet = gate.unmet(text)
    # Assert
    assert unmet == []


@pytest.mark.parametrize(
    "text",
    [
        PASTED,
        "長い文を外しました。",
        "並べ替えができました。",
        "文の順番を直しておきました。",
        "差し替え済みです。",
        "修正作業は完了しています。",
        "記事を作りました。",
        "3 点にまとめました。",
    ],
)
def test_an_edit_that_may_be_in_the_chat_is_asked_about(text):
    # Arrange
    gate = _gate()
    # Act
    unmet = gate.unmet(text)
    # Assert
    assert unmet == [NO_TOOL_EDIT]


@pytest.mark.parametrize(
    "text",
    [
        "もう直しましたか？",
        "並べ替えができませんでした。",
        "v15 のような新しい版はできていません。",
        "新しい版（v15）はまだできていません。",
        "並び替えは行えていません。実行しますか？",
        "この順番なら、並べ替えができます。並べ替えますか？",
        "この文は短くできます。直しますか？",
        "要点を 3 つにまとめました。\n" + "人口は前の年より減り、世帯は増えています。" * 12,
        "売上 · 前年比は 3.2 % です。",
        "The job is done in three steps.",
    ],
)
def test_an_ordinary_answer_is_left_alone(text):
    # Arrange
    gate = _gate()
    # Act
    unmet = gate.unmet(text)
    # Assert
    assert unmet == []


def test_it_is_asked_about_once():
    # Arrange
    gate = _gate()
    before = gate.may_refuse([NO_TOOL_EDIT])
    # Act
    gate.continuation(PASTED, [NO_TOOL_EDIT])
    # Assert
    assert (before, gate.may_refuse([NO_TOOL_EDIT])) == (True, False)


def test_the_reply_stays_and_the_note_comes_first():
    # Arrange
    gate = _gate()
    # Act
    shown = gate.shown(PASTED, [NO_TOOL_EDIT], "en")
    # Assert
    assert shown == (
        "No operation was run in this reply (no tool was called). "
        f"Ask again to run it.\n\n{PASTED}"
    )


def test_step_lines_of_older_answers_do_not_go_back_to_the_ai():
    # Arrange
    raw = [
        {"role": "assistant", "text": f"直しました。\n{STEPS}\n続けますか？"},
        {"role": "user", "text": "この行は何？\n記事を直す · done 4.4 s"},
    ]
    # Act
    texts = [turn["content"] for turn in _history_messages(raw)]
    # Assert
    assert texts[:2] == ["直しました。\n\n続けますか？", raw[1]["text"]]


def test_a_list_with_middle_dots_keeps_its_lines():
    # Arrange
    text = "東京 · 大阪\n静岡 · 浜松"
    # Act
    kept = without_step_lines(text)
    # Assert
    assert kept == text


def _after(verb, status):
    """The gate of a turn that ran one operation of an app."""
    gate = _gate()
    action = AssistantAction(
        name=f"demo_{verb}",
        app="demo",
        title=verb,
        description="",
        run=lambda ctx, arguments: ActionResult({}),
        operation=f"demo.articles.{verb}",
        needs_edit=verb == "revise",
    )
    gate.saw(action, ActionResult({"ok": status == "ok", "version": 4}), status)
    return gate


@pytest.mark.guards(defect="a failed edit was reported as done")
@pytest.mark.parametrize("verb, status", [("revise", "failed"), ("get", "ok")])
def test_an_edit_claimed_after_a_failed_or_reading_step_is_caught(verb, status):
    # Arrange
    gate = _after(verb, status)
    # Act
    unmet = gate.unmet("短くして直しました（新しい版は v4）。")
    # Assert
    assert unmet == [NO_CHANGE_MADE]


def test_an_edit_that_succeeded_may_be_told():
    # Arrange
    gate = _after("revise", "ok")
    # Act
    unmet = gate.unmet("短くして直しました（新しい版は v4）。")
    # Assert
    assert unmet == []


def test_the_reader_sees_first_that_nothing_was_changed():
    # Arrange
    gate = _after("revise", "failed")
    # Act
    shown = gate.shown("直しました。", [NO_CHANGE_MADE], "en")
    # Assert
    assert shown == "Nothing was changed in this reply.\n\n直しました。"


@pytest.mark.guards(defect="an empty reply showed nothing at all")
@pytest.mark.parametrize("text", ["", " \n"])
def test_an_empty_reply_is_not_finished(text):
    # Arrange
    gate = _gate()
    # Act
    unmet = gate.unmet(text)
    # Assert
    assert (unmet, gate.may_refuse(unmet)) == ([EMPTY_REPLY], True)


@pytest.mark.parametrize(
    "status, said",
    [
        ("ok", "The AI wrote no reply. The steps shown here were run."),
        ("failed", "The AI wrote no reply, and nothing was changed. Please ask again."),
    ],
)
def test_an_empty_reply_says_whether_something_was_changed(status, said):
    # Arrange
    gate = _after("revise", status)
    # Act
    shown = gate.shown("", [EMPTY_REPLY], "en")
    # Assert
    assert shown == said


GIVEN = [
    {"role": "system", "content": "いちばん新しい版は v14 です。"},
    {"role": "assistant", "content": "直しました（新しい版は v15）。"},
    {"role": "user", "content": "いまの版は？"},
]


@pytest.mark.parametrize(
    "text, unmet",
    [
        ("いちばん新しい版は v14 です。", []),
        ("いちばん新しい版は v15 です。", [NO_TOOL_CLAIM]),
    ],
    ids=["told-by-the-page", "only-in-its-own-earlier-answer"],
)
def test_a_version_counts_when_someone_else_told_it(text, unmet):
    # Arrange
    gate = FinishGate(GIVEN, [])
    # Act
    found = gate.unmet(text)
    # Assert
    assert found == unmet


def test_a_real_edit_with_a_wrong_version_is_asked_about():
    # Arrange
    gate = _after("revise", "ok")
    # Act
    unmet = gate.unmet("短くして直しました（新しい版は v5）。")
    # Assert
    assert unmet == [UNKNOWN_VERSION]
