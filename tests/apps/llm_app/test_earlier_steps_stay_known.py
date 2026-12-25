"""With the next question the AI gets the files its earlier steps worked with."""

import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from apps.infra.llm_app.assistant.earlier_steps import earlier_steps_note
from apps.infra.llm_app.models import AssistantStep

pytestmark = pytest.mark.django_db

INSIDE = SimpleNamespace(provider="Own", model="inside", clearance="confidential")
OUTSIDE = SimpleNamespace(provider="Groq", model="outside", clearance="public")
GONE = SimpleNamespace(provider="Gone", model="x", clearance="public")
BOTH = [INSIDE, OUTSIDE]
TALKED = [{"role": "user", "text": "a bar chart, please"}]
PROJECT = "ann/study"


@pytest.fixture
def ann():
    return User.objects.create_user("ann")


def _step(user, *, by=INSIDE, project=PROJECT, status="ok", hours=1, **arguments):
    step = AssistantStep.objects.create(
        user=user,
        turn_id=uuid.uuid4(),
        kind=AssistantStep.KIND_ACTION,
        name="plt_bar",
        project_ref=project,
        destination=f"{by.provider}:{by.model}",
        status=status,
        arguments=arguments,
    )
    AssistantStep.objects.filter(pk=step.pk).update(
        created_at=timezone.now() - timedelta(hours=hours)
    )


def _note(user, entry=INSIDE, history=TALKED, project=PROJECT):
    return earlier_steps_note(user, project, entry, BOTH, history)


def test_the_source_file_and_the_columns_are_named(ann):
    # Arrange
    _step(ann, x="month", data_file="data/monthly.csv")
    # Act
    note = _note(ann)
    # Assert
    assert "- plt_bar(data_file=data/monthly.csv, x=month): ok" in note


def test_a_list_of_data_and_a_long_text_do_not_go_along(ann):
    # Arrange
    _step(ann, y=[1, 2, 3], caption="long " * 60, output="figs/bar.png")
    # Act
    note = _note(ann)
    # Assert
    assert note.endswith("- plt_bar(output=figs/bar.png): ok")


def test_what_sounds_like_a_key_does_not_go_along(ann):
    # Arrange
    _step(ann, api_key="abc", output="figs/bar.png")
    # Act
    note = _note(ann)
    # Assert
    assert "abc" not in note


@pytest.mark.parametrize(
    "by, now, known",
    [
        (INSIDE, INSIDE, True),
        (INSIDE, OUTSIDE, False),
        (OUTSIDE, INSIDE, True),
        (GONE, OUTSIDE, False),  # no longer offered: counts as the highest
    ],
)
def test_a_step_goes_only_to_an_ai_cleared_as_high(ann, by, now, known):
    # Arrange
    _step(ann, by=by, data_file="data/interviews.csv")
    # Act
    note = _note(ann, entry=now)
    # Assert
    assert ("interviews" in note) is known


@pytest.mark.parametrize(
    "different",
    [{"status": "failed"}, {"hours": 30}, {"project": "ann/other"}],
    ids=["failed", "old", "another project"],
)
def test_other_steps_are_not_named(ann, different):
    # Arrange
    _step(ann, data_file="data/monthly.csv", **different)
    # Act
    note = _note(ann)
    # Assert
    assert note == ""


def test_steps_of_somebody_else_are_not_named(ann):
    # Arrange
    _step(User.objects.create_user("bob"), data_file="data/monthly.csv")
    # Act
    note = _note(ann)
    # Assert
    assert note == ""


def test_a_new_conversation_starts_clean(ann):
    # Arrange
    _step(ann, data_file="data/monthly.csv")
    # Act
    note = _note(ann, history=[])
    # Assert
    assert note == ""


def test_the_newest_six_stand_with_the_newest_last(ann):
    # Arrange
    for number in range(8):
        _step(ann, hours=10 - number, output=f"figs/{number}.png")
    # Act
    lines = _note(ann).splitlines()[1:]
    # Assert
    assert [line.split("/")[1][0] for line in lines] == list("234567")
