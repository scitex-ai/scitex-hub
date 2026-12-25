"""The page's present state stands right before the person's message."""

import sys

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User

from apps.infra.llm_app.assistant.page_state import (
    split_state,
    without_old_answers,
)
from apps.infra.llm_app.views.chat_managed import _chat_messages
from apps.infra.workspace_app.registry import register_module, unregister_module
from apps.infra.workspace_app.module_config import ModuleConfig

STATE = "=== 記事の今の状態（前の答えより優先する） ===\n「題」。最新の版は v20。\n\n9月の新車販売台数は1万3,790台。"
TEXT = f"SERI の役割\n\n{STATE}\n\n=== このプロジェクトの検証済みデータ ===\n有効回答 412件\n\n=== ここまで ==="


def test_the_state_leaves_the_system_text():
    # Arrange
    # Act
    rest, _messages = split_state(TEXT)
    # Assert
    assert rest == (
        "SERI の役割\n\n=== このプロジェクトの検証済みデータ ===\n有効回答 412件\n\n=== ここまで ==="
    )


def test_the_state_becomes_one_message_with_all_its_text():
    # Arrange
    # Act
    _rest, messages = split_state(TEXT)
    # Assert
    assert [STATE in m["content"] for m in messages] == [True]


def test_it_says_that_earlier_answers_do_not_count():
    # Arrange
    # Act
    _rest, messages = split_state(TEXT)
    # Assert
    assert "会話の中の以前の説明と違うときは、こちらが正しい" in messages[0]["content"]


def test_a_text_without_a_state_is_left_as_it_is():
    # Arrange
    text = "A guide.\n\n\n\n=== Data ===\n12"
    # Act
    result = split_state(text)
    # Assert
    assert result == (text, [])


@pytest.fixture
def app_with_state(tmp_path):
    """An installed module whose text for the assistant holds a state."""
    name = "state_app_for_test"
    (tmp_path / f"{name}.py").write_text(
        f"TEXT = {TEXT!r}\n\ndef assistant_prompt(request):\n    return TEXT\n",
        encoding="utf-8",
    )
    sys.path.insert(0, str(tmp_path))
    register_module(
        ModuleConfig(
            name="state-app",
            label="State",
            app_name="state_app",
            url="/apps/state-app/",
            assistant_prompt=f"{name}.assistant_prompt",
        )
    )
    yield "/apps/state-app/"
    unregister_module("state-app")
    sys.path.remove(str(tmp_path))
    sys.modules.pop(name, None)


@pytest.mark.django_db(transaction=True)
def test_the_model_gets_it_between_the_conversation_and_the_question(app_with_state):
    # Arrange
    user = User.objects.create_user("state-reader")
    data = {
        "prompt": "いまの台数は？",
        "context": {"page": app_with_state},
        "history": [
            {"role": "user", "text": "台数は？"},
            {"role": "assistant", "text": "10月1万4,008台です。"},
        ],
    }
    # Act
    messages = async_to_sync(_chat_messages)(data, user, can_act=False)
    # Assert
    assert [(m["role"], STATE in str(m["content"])) for m in messages] == [
        ("system", False),
        ("user", False),
        ("assistant", False),
        ("system", True),
        ("user", False),
    ]


def _talk(*turns):
    return [
        {"role": role, "text": text, "clearance": "confidential"}
        for question, answer in turns
        for role, text in (("user", question), ("assistant", answer))
    ]


TALK = _talk(
    ("台数は２万台に直して", "数値と出典を調べる · done 0.1 s\n\n10月1万4,008台です。"),
    ("並べ替えて", "記事を直す · done 4.4 s\n記事を直す · done 0.5 s\n\nv14 です。"),
    ("短くして", "短くしました。"),
    ("ありがとう", "どういたしまして。"),
)


def test_what_the_person_wrote_all_stays():
    # Arrange
    # Act
    kept = without_old_answers(TALK, "次は？")
    # Assert
    assert [t for t in kept if t["role"] == "user"] == TALK[::2]


def test_the_newest_answers_stay_as_they_are():
    # Arrange
    # Act
    kept = without_old_answers(TALK, "次は？")
    # Assert
    assert [kept[5], kept[7]] == [TALK[5], TALK[7]]


def test_an_older_answer_becomes_its_operations():
    # Arrange
    # Act
    kept = without_old_answers(TALK, "次は？")
    # Assert
    assert kept[3]["text"].startswith(
        "（以前の回答は省略しました。実行した操作：記事を直す（2 回）。"
    )


def test_an_older_answer_s_figures_are_gone():
    # Arrange
    # Act
    kept = without_old_answers(TALK, "次は？")
    # Assert
    assert "4,008" not in str(kept)


def test_the_newest_answer_to_the_same_question_is_left_out_too():
    # Arrange
    talk = _talk(("台数は２万台に直して。", "10月1万4,008台です。"))
    # Act
    kept = without_old_answers(talk, "台数は2万台に直して")
    # Assert
    assert "4,008" not in kept[1]["text"]


def test_the_clearance_of_a_message_is_kept():
    # Arrange
    # Act
    kept = without_old_answers(TALK, "次は？")
    # Assert
    assert {t["clearance"] for t in kept} == {"confidential"}


@pytest.mark.parametrize("history", [None, "text", [], [None, 3]])
def test_an_odd_conversation_is_left_as_it_is(history):
    # Arrange
    # Act
    kept = without_old_answers(history, "次は？")
    # Assert
    assert kept == history


def test_the_model_is_told_to_ask_about_an_answer_it_no_longer_sees():
    # Arrange
    # Act
    kept = without_old_answers(TALK, "さっきの案の2番目で")
    # Assert
    assert "推測せず、どの内容かを聞き返します" in kept[1]["text"]
