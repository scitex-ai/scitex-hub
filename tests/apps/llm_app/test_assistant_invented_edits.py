"""An edit the AI only talks about is not shown as one.

Dev, 2026-12-23: with the pane's step lines in the history, a model answered
two requests with "I edited it (new version v4)", called no tool, and wrote
step lines of its own.
"""

import pytest

from apps.infra.llm_app.assistant.finish_gate import FinishGate
from apps.infra.llm_app.assistant.reply_check import (
    NO_TOOL_CLAIM,
    NO_TOOL_EDIT,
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
    ],
)
def test_an_invented_edit_is_a_false_claim(text):
    # Arrange
    gate = _gate()
    # Act
    unmet = gate.unmet(text)
    # Assert
    assert unmet == [NO_TOOL_CLAIM]


@pytest.mark.parametrize("text", [FIRST, PASTED])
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
