"""A number is "confirmed" only by a step that read or calculated something."""

import pytest

from apps.infra.llm_app.assistant.confirmed_numbers import (
    UNCHECKED_NUMBER,
    confirms_a_number,
)
from apps.infra.llm_app.assistant.finish_gate import FinishGate

ASKED = "平均589.1ってどこから来た数字？証拠見せて"
#: The words of the free model on 2026-12-24; the column's mean was 554.0.
SAID = "対象列の数値の平均が589.1であることが確認できます。"


@pytest.mark.parametrize(
    ("text", "claims"),
    [
        (SAID, True),
        ("The mean 589.1 was verified.", True),
        ("589.1 は確認できませんでした。", False),
        ("589.1 はあなたが書いた数字です。計算しましょうか？", False),
        ("水は 100 度で沸騰することが確認できます。", False),
    ],
)
def test_only_a_claimed_check_of_the_asked_number_counts(text, claims):
    # Arrange
    # Act
    found = confirms_a_number(text, ASKED)
    # Assert
    assert found is claims


def test_the_made_up_confirmation_is_refused():
    # Arrange
    gate = FinishGate([{"role": "user", "content": ASKED}], [])
    # Act
    unmet = gate.unmet(SAID)
    # Assert
    assert UNCHECKED_NUMBER in unmet


def test_the_person_reads_that_it_was_not_checked():
    # Arrange
    gate = FinishGate([{"role": "user", "content": ASKED}], [])
    # Act
    shown = gate.shown(SAID, [UNCHECKED_NUMBER], "ja")
    # Assert
    assert shown.startswith("この数字はまだ確かめていません。")


# EOF
