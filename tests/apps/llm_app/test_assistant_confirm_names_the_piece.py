"""The card that asks before something becomes visible names what it is."""

import dataclasses

import pytest

from apps.infra.llm_app.assistant.actions import ActionResult, AssistantAction
from apps.infra.llm_app.assistant.turn_texts import confirm_texts

PIECE = {"version": "v1", "title": "熱海市  100% の\n経済構造", "issue": "2027-01"}


def _action(
    verb="publish", exposing=True, required=("issue", "title", "version"), labels=()
):
    return AssistantAction(
        name="articles_publish",
        app="SERI",
        title="記事を公開する",
        description="",
        run=lambda ctx, arguments: ActionResult({"ok": True}),
        parameters={
            "type": "object",
            "properties": {name: {"title": label} for name, label in labels},
            "required": list(required),
        },
        exposing=exposing,
        destructive=not exposing,
        verb=verb,
    )


def test_the_card_shows_the_piece_in_the_declared_order():
    # Arrange
    action = _action()
    # Act
    question = confirm_texts(action, action.title, "en", PIECE)["question"]
    # Assert
    assert question.splitlines()[1:] == ["2027-01", "熱海市 100% の 経済構造", "v1"]


def test_a_declared_label_stands_before_its_value():
    # Arrange
    action = _action(labels=(("issue", "号"), ("version", "版")))
    # Act
    question = confirm_texts(action, action.title, "en", PIECE)["question"]
    # Assert
    assert question.splitlines()[1:] == [
        "号: 2027-01",
        "熱海市 100% の 経済構造",
        "版: v1",
    ]


@pytest.mark.parametrize(
    "action, arguments",
    [
        (_action(required=()), PIECE),  # nothing is required
        (_action(), "not an object"),
        (_action(), {}),
        (_action(verb="delete", exposing=False), PIECE),  # not made visible
    ],
)
def test_without_a_named_piece_the_question_stays_one_line(action, arguments):
    # Arrange
    label = action.title
    # Act
    question = confirm_texts(action, label, "en", arguments)["question"]
    # Assert
    assert len(question.splitlines()) == 1


def test_a_call_that_exposes_by_its_arguments_says_so():
    # Arrange
    action = dataclasses.replace(
        _action(verb="create", exposing=False, required=("title",)),
        destructive=False,
        exposes_with=lambda given: given.get("visibility") == "public",
    )
    # Act
    question = confirm_texts(
        action, "New project", "en", {"title": "Lab", "visibility": "public"}
    )["question"]
    # Assert
    assert question.splitlines() == [
        "“New project” makes the result visible to others. Run it?",
        "Lab",
    ]
