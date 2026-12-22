"""The card that asks before something becomes visible names what it is."""

import pytest

from apps.infra.llm_app.assistant.actions import ActionResult, AssistantAction
from apps.infra.llm_app.assistant.turn_texts import confirm_texts

PIECE = {"version": "v1", "title": "熱海市  100% の\n経済構造", "issue": "2027-01"}


def _action(verb="publish", exposing=True, required=("issue", "title", "version")):
    return AssistantAction(
        name="articles_publish",
        app="SERI",
        title="記事を公開する",
        description="",
        run=lambda ctx, arguments: ActionResult({"ok": True}),
        parameters={"type": "object", "properties": {}, "required": list(required)},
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
