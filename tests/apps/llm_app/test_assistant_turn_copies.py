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
    HeldProvider,
    destination,
    post,
    signed_in,
    turn_records,
)
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import _stream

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


def _add(client, session, role, text, scope="", **extra):
    client.post(
        reverse("llm_app:api_session_add_message", args=[session.id]),
        {"role": role, "text": text, "history_scope": scope, **extra},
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


def _marks() -> list:
    return list(
        ChatMessage.objects.order_by("pk").values_list("recorded_turn", "turn_id")
    )


@pytest.mark.django_db(transaction=True)
def test_a_message_is_marked_by_the_turn_the_server_named(person):
    # Arrange: a real turn; its answer carries the name.
    session = ChatSession.objects.create(user=person)
    client = signed_in(person)
    with HeldProvider("ok") as provider:
        with destination(provider.base, record_turns=True, tools=False) as chosen:
            answer = post(client, chosen, "a question")
            _stream(answer)
    # Act
    _add(client, session, "error", "something else", turn=answer["X-SciTeX-Turn"])
    # Assert
    assert _marks() == [(True, turn_records().get().turn_id)]


@pytest.mark.django_db(transaction=True)
def test_a_text_of_a_recorded_turn_is_marked_without_any_name(person):
    # Arrange: the client names neither the turn nor the destination.
    session = ChatSession.objects.create(user=person)
    client = signed_in(person)
    with HeldProvider("the answer") as provider:
        with destination(provider.base, record_turns=True, tools=False) as chosen:
            _stream(post(client, chosen, "a question"))
    # Act
    _add(client, session, "assistant", "the answer")
    _add(client, session, "user", "a question")
    # Assert
    assert _marks() == [(True, turn_records().get().turn_id)] * 2


@pytest.mark.parametrize("role", ["user", "assistant", "error"])
def test_a_message_naming_no_turn_follows_its_conversation(person, role):
    # Arrange: the conversation contains a recorded turn.
    session = _saved(person, RECENT)
    # Act
    _add(signed_in(person), session, role, "no turn, no scope")
    # Assert
    assert _marks()[-1] == (True, None)


def test_a_changed_configuration_does_not_unmark(person):
    # Arrange: the scope names a destination the list no longer has.
    session = _saved(person, RECENT)
    # Act
    with destination(BASE, record_turns=True):
        _add(signed_in(person), session, "assistant", "late", json.dumps(["old", None]))
    # Assert
    assert _marks()[-1] == (True, None)


@pytest.mark.parametrize("name", ["made-up", "of-another-person"])
def test_a_name_the_server_did_not_give_this_person_marks_too(person, name):
    # Arrange
    if name == "of-another-person":
        from apps.infra.llm_app.turn_copies import name_turn

        name = name_turn(User.objects.create_user("other"), uuid.uuid4().hex)
    session = ChatSession.objects.create(user=person)
    # Act
    _add(signed_in(person), session, "user", "hello", turn=name)
    # Assert
    assert _marks() == [(True, None)]


def test_a_message_goes_with_its_own_turns_record(person):
    # Arrange: saved after the turn; by its own age it would stay longer.
    turn = _turn(person, OLD).turn_id
    session = _saved(person, RECENT)
    ChatMessage.objects.update(turn_id=turn)
    # Act
    _purge()
    # Assert
    assert ChatSession.objects.filter(pk=session.pk).exists() is False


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
