"""A project's monthly usage counts each run once, and only its own turns."""

import datetime as dt
import uuid

import pytest
from django.utils import timezone

from apps.infra.llm_app.assistant.usage import assistant_usage
from apps.infra.llm_app.models import AssistantStep

REF = "reader/lab"


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user(username="reader")


def _step(user, turn, *, status="ok", kind="action", age=0):
    """A step of *turn*, *age* seconds old."""
    step = AssistantStep.objects.create(
        user=user,
        project_ref=REF,
        turn_id=uuid.uuid5(uuid.NAMESPACE_URL, turn),
        kind=kind,
        name="x.run",
        status=status,
    )
    AssistantStep.objects.filter(pk=step.pk).update(
        created_at=timezone.now() - dt.timedelta(seconds=age)
    )


@pytest.mark.django_db
def test_an_approved_action_is_counted_once(user):
    # Arrange: the question to the user (answered), then the run it allowed.
    _step(user, "t1", status="confirmed")
    _step(user, "t2")
    # Act
    usage = assistant_usage(user, REF)
    # Assert
    assert (usage["actions"]["runs"], usage["by_action"]["x.run"]["runs"]) == (1, 1)


@pytest.mark.django_db
def test_an_earlier_project_of_the_same_name_is_not_counted(user):
    # Arrange: a turn that began before the project was created, and one after.
    _step(user, "old", age=30)
    _step(user, "old", age=1)
    _step(user, "new", age=1)
    # Act
    usage = assistant_usage(user, REF, since=timezone.now() - dt.timedelta(seconds=10))
    # Assert
    assert (usage["turns"], usage["actions"]["runs"]) == (1, 1)
