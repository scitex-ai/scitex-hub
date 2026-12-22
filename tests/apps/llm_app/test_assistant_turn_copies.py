"""The Hub's other copies of a recorded turn go when its record does.

People sign that their input and output are "kept for one year, then deleted
automatically"; the step log and the saved conversation hold them too. Real
rows, the real sessions API, the scheduled task itself.
"""

import json
import uuid
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone

from apps.infra.llm_app.models import AssistantStep, ChatMessage, ChatSession
from tests.apps.llm_app.restricted_destination import (
    destination,
    signed_in,
    turn_records,
)

pytestmark = pytest.mark.django_db
BASE = "http://campus.example/v1"
OLD, RECENT = timedelta(days=366), timedelta(days=364)


@pytest.fixture
def person():
    return User.objects.create_user("copied-person")


def _purge() -> None:
    from apps.infra.llm_app.tasks import purge_old_turn_records

    purge_old_turn_records()


def _turn(person, age):
    """A recorded turn of that age and the step it logged."""
    turn_id = uuid.uuid4()
    turn_records().create(
        turn_id=turn_id,
        user_id=person.pk,
        username=person.username,
        started_at=timezone.now() - age,
    )
    return AssistantStep.objects.create(
        user=person,
        turn_id=turn_id,
        kind="action",
        name="save_note",
        status="ok",
        duration_ms=12,
        arguments={"text": "what was entered"},
        result_text="what came back",
    )


def _saved(person, age, *, text="what was entered", session=None, recorded=True):
    session = session or ChatSession.objects.create(user=person, title=text)
    message = ChatMessage.objects.create(
        session=session, role="user", text=text, recorded_turn=recorded
    )
    ChatMessage.objects.filter(pk=message.pk).update(created_at=timezone.now() - age)
    return session


def _add(client, session, role, text, scope=""):
    client.post(
        reverse("llm_app:api_session_add_message", args=[session.id]),
        {"role": role, "text": text, "history_scope": scope},
        content_type="application/json",
    )


# --- the step log -----------------------------------------------------------------


@pytest.mark.parametrize(
    "age, kept",
    [
        (OLD, ({}, "", 12)),
        (RECENT, ({"text": "what was entered"}, "what came back", 12)),
    ],
)
def test_a_step_loses_its_content_with_the_record(person, age, kept):
    # Arrange
    step = _turn(person, age)
    # Act
    _purge()
    # Assert
    step.refresh_from_db()
    assert (step.arguments, step.result_text, step.duration_ms) == kept


# --- the saved conversation ---------------------------------------------------------


def test_the_browsers_copy_is_marked_when_it_is_saved(person):
    # Arrange
    session = ChatSession.objects.create(user=person)
    # Act
    with destination(BASE, record_turns=True) as chosen:
        _add(signed_in(person), session, "user", "hi", json.dumps([chosen, None]))
    # Assert
    assert ChatMessage.objects.get().recorded_turn is True


def test_a_failed_answer_without_a_scope_follows_its_question(person):
    # Arrange
    session = ChatSession.objects.create(user=person)
    client = signed_in(person)
    # Act
    with destination(BASE, record_turns=True) as chosen:
        _add(client, session, "user", "hi", json.dumps([chosen, None]))
        _add(client, session, "assistant", "half an ans")
    # Assert
    assert ChatMessage.objects.get(role="assistant").recorded_turn is True


def test_an_ordinary_destinations_messages_are_not_marked(person):
    # Arrange
    session = ChatSession.objects.create(user=person)
    # Act
    with destination(BASE) as chosen:
        _add(signed_in(person), session, "user", "hi", json.dumps([chosen, None]))
    # Assert
    assert ChatMessage.objects.get().recorded_turn is False


def test_an_expired_conversation_is_deleted(person):
    # Arrange
    _saved(person, OLD)
    # Act
    _purge()
    # Assert
    assert (ChatMessage.objects.count(), ChatSession.objects.count()) == (0, 0)


def test_messages_within_the_period_stay(person):
    # Arrange
    _saved(person, RECENT)
    # Act
    _purge()
    # Assert
    assert ChatMessage.objects.count() == 1


def test_messages_of_ordinary_destinations_are_never_purged(person):
    # Arrange
    _saved(person, OLD, recorded=False)
    # Act
    _purge()
    # Assert
    assert ChatMessage.objects.count() == 1


def test_a_title_made_from_an_erased_message_is_reset(person):
    # Arrange: a later message keeps the conversation.
    session = _saved(person, OLD, text="what was entered")
    _saved(person, RECENT, text="later", session=session)
    # Act
    _purge()
    # Assert
    session.refresh_from_db()
    assert session.title == "New chat"


def test_a_shared_conversation_no_longer_shows_the_erased_messages(person):
    # Arrange
    session = _saved(person, OLD, text="what was entered")
    _saved(person, RECENT, text="later", session=session)
    ChatSession.objects.filter(pk=session.pk).update(is_shared=True)
    _purge()
    # Act
    shown = signed_in(person).get(
        reverse("llm_app:api_shared_session", args=[session.share_token])
    )
    # Assert
    assert [m["text"] for m in shown.json()["messages"]] == ["later"]


# EOF
