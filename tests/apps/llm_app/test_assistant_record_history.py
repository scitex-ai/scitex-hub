"""No text stays on record past its own year, though later turns send it again.

A conversation is sent whole with every question. A later turn's record refers
to the turn that holds a message instead of storing it again. Real turns over
HTTP, real rows, the real purge.
"""

import json
import logging
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from tests.apps.llm_app.restricted_destination import (
    HeldProvider,
    destination,
    post,
    signed_in,
    turn_records,
)
from tests.apps.llm_app.test_assistant_app_operations import _user_project
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import (
    _Provider,
    _stream,
)
from tests.apps.llm_app.test_assistant_turn_records import (
    _figure_replies,
    _tool_turn,
)

pytestmark = pytest.mark.django_db(transaction=True)
FIRST, ANSWER = "the day-one question", "The **day-one** answer."


@pytest.fixture
def person():
    return User.objects.create_user("returning-person")


def _said(role, text) -> dict:
    return {"role": role, "text": text}


HISTORY = [_said("user", FIRST), _said("assistant", ANSWER)]


def _turn(person, prompt, *, reply="ok", history=(), **extra):
    """One recorded text turn; its record and what the provider received."""
    with HeldProvider(reply) as provider:
        with destination(provider.base, record_turns=True, tools=False) as chosen:
            client = signed_in(person)
            _stream(post(client, chosen, prompt, history=list(history), **extra))
    return turn_records().last(), provider.requests[0]["messages"]


def _aged(record, days: int) -> None:
    started = timezone.now() - timedelta(days=days)
    turn_records().filter(pk=record.pk).update(started_at=started)


def _purge() -> None:
    from apps.infra.llm_app.tasks import purge_old_turn_records

    purge_old_turn_records()


def _everything_stored() -> str:
    """All turn records and texts, as one string."""
    texts = [t for r in turn_records() for t in r.texts.values_list("text", flat=True)]
    rows = list(turn_records().values("prompt", "reply", "rounds", "tool_calls"))
    return json.dumps([rows, texts], ensure_ascii=False)


def _earlier(record, index=0) -> dict:
    """The stored form of an earlier message of the record's first request."""
    spoken = [m for m in record.rounds[0]["messages"] if m["role"] != "system"]
    return spoken[index]


def _shown(record) -> str:
    from apps.infra.llm_app.assistant.record_history import resolved

    return json.dumps(resolved(record.rounds), ensure_ascii=False)


@pytest.fixture
def two_turns(person):
    """A day-1 turn and a day-300 turn that sent it again, on day 366."""
    first, _sent = _turn(person, FIRST, reply=ANSWER)
    later, _sent = _turn(person, "the day-300 question", history=HISTORY)
    _aged(first, 366)
    _aged(later, 66)
    return first, later


# --- a reference instead of the text ------------------------------------------------


def test_a_question_sent_again_is_stored_as_a_reference(person):
    # Arrange
    first, _sent = _turn(person, FIRST, reply=ANSWER)
    # Act
    later, _sent = _turn(person, "next", history=HISTORY)
    # Assert
    assert _earlier(later)["history"]["turn_id"] == first.turn_id.hex


def test_an_answer_sent_again_is_stored_as_a_reference(person):
    # Arrange
    first, _sent = _turn(person, FIRST, reply=ANSWER)
    # Act
    later, _sent = _turn(person, "next", history=HISTORY)
    # Assert
    assert _earlier(later, 1)["history"]["turn_id"] == first.turn_id.hex


def test_the_provider_still_gets_the_whole_conversation(person):
    # Arrange
    _turn(person, FIRST, reply=ANSWER)
    # Act
    _record, sent = _turn(person, "next", history=HISTORY)
    # Assert
    assert [m["content"] for m in sent[1:]] == [FIRST, ANSWER, "next"]


def test_the_day_one_text_is_gone_after_its_year(two_turns):
    # Arrange
    texts = (FIRST, ANSWER)
    # Act
    _purge()
    # Assert
    stored = _everything_stored()
    assert [text in stored for text in texts] == [False, False]


def test_the_later_turn_keeps_its_own_text(two_turns):
    # Arrange
    _first, later = two_turns
    # Act
    _purge()
    # Assert
    assert turn_records().get(pk=later.pk).prompt == "the day-300 question"


def test_a_reader_sees_the_text_a_reference_stands_for(person):
    # Arrange
    _turn(person, FIRST, reply=ANSWER)
    later, _sent = _turn(person, "next", history=HISTORY)
    # Act
    shown = _shown(later)
    # Assert
    assert (FIRST in shown, ANSWER in shown) == (True, True)


def test_a_reader_sees_that_a_text_was_deleted(two_turns):
    # Arrange
    first, later = two_turns
    _purge()
    # Act
    shown = _shown(later)
    # Assert
    assert f"[deleted with turn {first.turn_id.hex}]" in shown


def test_an_expired_text_is_not_shown_before_the_purge(two_turns):
    # Arrange
    _first, later = two_turns
    # Act
    shown = _shown(later)
    # Assert
    assert FIRST not in shown


def test_every_round_of_a_tool_turn_refers_to_it(demo_app):
    # Arrange
    user, _project, _root = _user_project(demo_app, "history-owner", slug="other")
    _turn(user, FIRST, reply=ANSWER)
    # Act
    with _Provider(_figure_replies()) as provider:
        with destination(provider.base, record_turns=True) as chosen:
            _stream(post(signed_in(user), chosen, "plot it", history=HISTORY))
    # Assert
    assert FIRST not in json.dumps(turn_records().last().rounds)


# --- what matches ---------------------------------------------------------------------


def _left_out(person, history) -> tuple[list, list]:
    """What the provider got of *history*, and the pane's notes about it."""
    with HeldProvider("ok") as provider:
        with destination(provider.base, record_turns=True, tools=False) as chosen:
            events = _stream(
                post(signed_in(person), chosen, "next", history=list(history))
            )
    sent = [m["content"] for m in provider.requests[0]["messages"][1:-1]]
    return sent, [e["text"] for e in events if e["type"] == "history_left_out"]


def test_a_text_is_not_stored_again_after_its_purge(person):
    # Arrange: the browser still has the conversation when the year is over.
    first, _sent = _turn(person, FIRST, reply=ANSWER)
    _aged(first, 366)
    _purge()
    # Act
    _turn(person, "next", history=HISTORY)
    # Assert
    stored = _everything_stored()
    assert (FIRST in stored, ANSWER in stored) == (False, False)


@pytest.mark.parametrize("purged", [True, False])
def test_an_expired_message_is_not_sent_and_the_pane_says_so(person, purged):
    # Arrange
    first, _sent = _turn(person, FIRST, reply=ANSWER)
    _aged(first, 366)
    if purged:
        _purge()
    # Act
    sent, notes = _left_out(person, HISTORY)
    # Assert
    assert (sent, len(notes)) == ([], 1)


@pytest.mark.parametrize(
    "message",
    [_said("user", "asked elsewhere"), _said("user", FIRST + " (edited)")],
)
def test_a_message_that_was_never_recorded_is_not_sent(person, message):
    # Arrange
    _turn(person, FIRST, reply=ANSWER)
    # Act
    sent, notes = _left_out(person, [message, HISTORY[1]])
    # Assert
    assert (sent, len(notes)) == ([ANSWER], 1)


def test_another_persons_identical_text_is_not_a_match(person):
    # Arrange
    _turn(User.objects.create_user("someone-else"), FIRST, reply=ANSWER)
    # Act
    sent, _notes = _left_out(person, HISTORY)
    # Assert
    assert sent == []


def test_a_conversation_on_record_is_sent_without_a_note(person):
    # Arrange
    _turn(person, FIRST, reply=ANSWER)
    # Act
    sent, notes = _left_out(person, HISTORY)
    # Assert
    assert (sent, notes) == ([FIRST, ANSWER], [])


def test_the_non_streaming_endpoint_says_so_too(person):
    # Arrange
    with HeldProvider("ok") as provider:
        with destination(provider.base, record_turns=True, tools=False) as chosen:
            # Act
            answer = post(
                signed_in(person), chosen, stream=False, history=list(HISTORY)
            ).json()
    # Assert
    assert "no longer available" in answer["history_left_out"]


def test_a_long_message_cut_by_the_browser_is_a_match(person):
    # Arrange: the browser sends the first 8000 UTF-16 units of a message; within
    # the default history budget, or the Hub would not send it at all.
    long = "a" * 7_990 + "🙂" * 20
    first, _sent = _turn(person, long)
    cut = long.encode("utf-16-le")[:16_000].decode("utf-16-le")
    # Act
    later, _sent = _turn(person, "next", history=[_said("user", cut)])
    # Assert
    assert _earlier(later)["history"]["turn_id"] == first.turn_id.hex


def test_a_message_with_files_is_matched_by_the_form_the_pane_shows(person):
    # Arrange
    sent = "read it\n\nAttached files (saved in the user's workspace):\n- /d/a.csv"
    shown = "read it\nAttached: a.csv"
    first, _sent = _turn(person, sent, shown_prompt=shown)
    # Act
    later, _sent = _turn(person, "next", history=[_said("user", shown)])
    # Assert
    assert _earlier(later)["history"]["turn_id"] == first.turn_id.hex


def test_a_masked_secret_is_matched_too(person):
    # Arrange
    secret = "key sk-" + "a1b2c3d4" * 4
    first, _sent = _turn(person, secret)
    # Act
    later, _sent = _turn(person, "next", history=[_said("user", secret)])
    # Assert
    assert _earlier(later)["history"]["turn_id"] == first.turn_id.hex


# --- the provider's own words ------------------------------------------------------------

QUOTED = "invalid input: 'what the person typed'"


@pytest.fixture
def refusing():
    """A provider that answers 400 and quotes the request."""
    with HeldProvider(status=400) as provider:
        provider.error = {"error": {"message": QUOTED, "code": "bad_request"}}
        yield provider


@pytest.mark.parametrize("tools", [True, False])
def test_a_providers_words_are_not_logged_for_a_recording_ai(
    demo_app, refusing, caplog, tools
):
    # Arrange
    caplog.set_level(logging.DEBUG)
    # Act
    _tool_turn(demo_app, refusing, "logged-owner", tools=tools)
    # Assert
    assert "what the person typed" not in caplog.text


@pytest.mark.parametrize("tools", [True, False])
def test_a_providers_words_are_on_the_turns_record(demo_app, refusing, tools):
    # Arrange
    owner = "worded-owner"
    # Act
    _tool_turn(demo_app, refusing, owner, tools=tools)
    # Assert
    assert turn_records().get().rounds[0]["provider_message"] == QUOTED


def test_the_log_has_the_status_the_code_and_the_length(demo_app, refusing, caplog):
    # Arrange
    caplog.set_level(logging.WARNING)
    # Act
    _tool_turn(demo_app, refusing, "length-owner")
    # Assert
    assert f"answered 400 bad_request: {len(QUOTED)} characters" in caplog.text


def test_the_browser_does_not_get_the_providers_words(demo_app, refusing):
    # Arrange
    owner = "browser-owner"
    # Act
    events, _user = _tool_turn(demo_app, refusing, owner, tools=False)
    # Assert
    assert "what the person typed" not in json.dumps(events)


# --- the cache of repeated API calls ------------------------------------------------------


def test_the_replay_cache_keeps_a_result_at_most_a_day():
    # Arrange
    from django.conf import settings
    from django.utils.module_loading import import_string

    # Act
    store = import_string(settings.SCITEX_API_IDEMPOTENCY_STORE)()
    # Assert
    assert store.timeout <= 24 * 3600


# EOF
