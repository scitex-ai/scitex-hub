"""A destination with ``"record_turns": true`` keeps the server's own record.

The computing centre asks project members to know and manage what outside
people enter. The browser saved prompts and replies, so failed, interrupted
and direct-API turns were missing and users could delete them.

Real pieces: the Hub's chat endpoints, a real provider server over HTTP, real
ASGI disconnects, the real database (its table really missing in one test).
"""

import json
from contextlib import suppress

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.db import connection
from django.urls import reverse

from apps.infra.accounts_app.models import UserProfile
from apps.infra.llm_app.assistant import destinations, transport
from apps.infra.llm_app.models import ChatMessage, ChatSession
from tests.apps.llm_app.restricted_destination import (
    HeldProvider,
    destination,
    leave_mid_turn,
    post,
    signed_in,
    turn_records,
    without_table,
)
from tests.apps.llm_app.test_assistant_app_operations import (
    GENERATE,
    PACKAGE,
    _call,
    _user_project,
)
from tests.apps.llm_app.test_assistant_malformed_tool_call import MALFORMED
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import (
    _Provider,
    _stream,
)
from tests.apps.llm_app.test_assistant_tool_turns import _GroqLike

pytestmark = pytest.mark.django_db(transaction=True)
SECRET = "sk-" + "a1b2c3d4" * 4
PNG = "iVBORw0KGgoAAAANSUhEUg=="


@pytest.fixture
def person():
    return User.objects.create_user("recorded-person")


def _text_turn(person, provider, prompt="hello", **extra):
    """One turn on a recording destination without tools; its events."""
    with destination(provider.base, record_turns=True, tools=False) as chosen:
        return _stream(post(signed_in(person), chosen, prompt, **extra))


def _tool_turn(demo_app, provider, username, **flags):
    """One turn on the demo app's page, tools offered; ``(events, user)``."""
    user, _project, _root = _user_project(demo_app, username)
    ref = f"{username}/survey"
    page = {"page": f"/apps/{PACKAGE}/?project={ref}", "project_slug": ref}
    with destination(provider.base, record_turns=True, **flags) as chosen:
        events = _stream(post(signed_in(user), chosen, "plot it", context=page))
    return events, user


def _figure_replies(final="Figure generated."):
    call = _call("c1", GENERATE, {"title": "CPI"})
    return [{"content": None, "tool_calls": [call]}, {"content": final}]


# --- the record of a normal turn -----------------------------------------------


def test_the_record_is_committed_before_the_provider_is_called(person):
    # Arrange: the provider reads the table when the request arrives.
    seen = []

    def look(_sent):
        seen.extend(turn_records().values_list("status", "ended_at"))
        connection.close()

    # Act
    with HeldProvider(on_request=look) as provider:
        _text_turn(person, provider)
    # Assert
    assert seen == [("started", None)]


def test_a_text_only_turn_is_recorded_as_completed(person):
    # Arrange
    fields = ("user_id", "username", "model", "prompt", "reply", "status")
    # Act
    with HeldProvider("the answer") as provider:
        _text_turn(person, provider, "the question")
    # Assert
    assert list(turn_records().values_list(*fields)) == [
        (
            person.pk,
            "recorded-person",
            "restricted-model",
            "the question",
            "the answer",
            "completed",
        )
    ]


def test_the_recorded_messages_are_those_the_provider_received(person):
    # Arrange
    history = [{"role": "user", "content": "before"}]
    # Act
    with HeldProvider() as provider:
        _text_turn(person, provider, history=history)
    # Assert
    assert turn_records().get().rounds[0]["messages"] == (
        provider.requests[0]["messages"]
    )


def test_the_non_streaming_endpoint_is_recorded_too(person):
    # Arrange
    client = signed_in(person)
    # Act
    with HeldProvider("plain") as provider:
        with destination(provider.base, record_turns=True) as chosen:
            post(client, chosen, stream=False)
    # Assert
    assert list(turn_records().values_list("reply", "status")) == [
        ("plain", "completed")
    ]


def test_a_chat_only_turn_is_recorded(person):
    # Arrange
    UserProfile.objects.update_or_create(
        user=person, defaults={"assistant_chat_only": True}
    )
    # Act
    with HeldProvider("words only") as provider:
        with destination(provider.base, record_turns=True) as chosen:
            _stream(post(signed_in(person), chosen))
    # Assert
    assert list(turn_records().values_list("reply", "status")) == [
        ("words only", "completed")
    ]


def test_a_destination_without_the_flag_records_nothing(person):
    # Arrange
    client = signed_in(person)
    # Act
    with HeldProvider() as provider:
        with destination(provider.base, tools=False) as chosen:
            _stream(post(client, chosen))
    # Assert
    assert (len(provider.requests), turn_records().count()) == (1, 0)


# --- tools ---------------------------------------------------------------------


def _spoken(messages: list) -> list:
    """Without the system text: it names the project's folder, masked to ~."""
    return [m for m in messages if m["role"] != "system"]


def test_every_round_of_a_tool_turn_is_recorded(demo_app):
    # Arrange
    replies = _figure_replies()
    # Act
    with _Provider(replies) as provider:
        _tool_turn(demo_app, provider, "round-owner")
    # Assert
    assert [_spoken(r["messages"]) for r in turn_records().get().rounds] == [
        _spoken(r["body"]["messages"]) for r in provider.requests
    ]


def test_a_tool_call_is_recorded_with_its_whole_result(demo_app):
    # Arrange: the model reads at most 200 characters of a result.
    replies = _figure_replies()
    # Act
    with _Provider(replies) as provider:
        _tool_turn(demo_app, provider, "tool-owner", result_chars=200)
    # Assert
    (call,) = turn_records().get().tool_calls
    assert (call["name"], call["arguments"], call["status"], "fig-1" in str(call)) == (
        GENERATE,
        {"title": "CPI"},
        "ok",
        True,
    )


def test_a_call_the_hub_did_not_run_is_recorded(demo_app):
    # Arrange
    replies = [
        {"content": None, "tool_calls": [_call("c1", "no_such_tool", {"a": 1})]},
        {"content": "Sorry."},
    ]
    # Act
    with _Provider(replies) as provider:
        _tool_turn(demo_app, provider, "unknown-tool-owner")
    # Assert
    (call,) = turn_records().get().tool_calls
    assert (call["name"], call["status"]) == ("no_such_tool", "failed")


def test_the_record_shares_its_turn_id_with_the_step_log(demo_app):
    # Arrange
    from apps.infra.llm_app.models import AssistantStep

    # Act
    with _Provider(_figure_replies()) as provider:
        _events, user = _tool_turn(demo_app, provider, "id-owner")
    # Assert
    assert set(
        AssistantStep.objects.filter(user=user).values_list("turn_id", flat=True)
    ) == {turn_records().get().turn_id}


def test_the_record_names_the_project(demo_app):
    # Arrange
    replies = [{"content": "ok"}]
    # Act
    with _Provider(replies) as provider:
        _tool_turn(demo_app, provider, "project-owner")
    # Assert
    assert turn_records().get().project_ref == "project-owner/survey"


# --- no record, nothing sent ---------------------------------------------------


def test_without_a_record_nothing_is_sent(person):
    # Arrange
    prompt = 'not for the provider'
    # Act: the table is really missing.
    with HeldProvider() as provider, without_table("AssistantTurnRecord"):
        _text_turn(person, provider, prompt)
    # Assert
    assert provider.requests == []


def test_without_a_record_the_user_is_told(person):
    # Arrange
    missing = "AssistantTurnRecord"
    # Act
    with HeldProvider() as provider, without_table(missing):
        events = _text_turn(person, provider)
    # Assert
    assert [e.get("category") for e in events] == ["not_recorded"]


def test_a_record_lost_during_the_turn_stops_the_next_request(demo_app):
    # Arrange: the row disappears while the first request is answered.
    class Losing(list):
        def append(self, item):
            super().append(item)
            turn_records().delete()
            connection.close()

    # Act
    with _Provider(_figure_replies()) as provider:
        provider.requests = Losing()
        _tool_turn(demo_app, provider, "lost-owner")
    # Assert
    assert len(provider.requests) == 1


def test_the_transport_refuses_a_request_that_is_not_on_record(person):
    # Arrange: any other caller, going straight to the transport.
    messages = [{"role": "user", "content": "hi"}]
    with HeldProvider() as provider:
        with destination(provider.base, record_turns=True):
            (entry,) = [e for e in destinations.catalog(person) if e.record_turns]
            # Act
            with suppress(transport.TransportError):
                transport.complete(entry, messages)
    # Assert
    assert provider.requests == []


def _malformed_first(demo_app, username, before_repeat=None):
    """A tool turn whose first tool call the provider could not read."""
    with _GroqLike([MALFORMED, *_figure_replies()]) as provider:
        if before_repeat is not None:
            provider.requests = _Watched(before_repeat)
        _tool_turn(demo_app, provider, username)
    return provider


class _Watched(list):
    """The provider's requests; calls *after* once the first one arrived."""

    def __init__(self, after):
        super().__init__()
        self.after = after

    def append(self, item):
        super().append(item)
        if len(self) == 1:
            self.after()
            connection.close()  # the provider's own thread


def test_a_request_repeated_with_a_note_is_on_record(demo_app):
    # Arrange
    note = transport.MALFORMED_CALL_NOTE
    # Act
    provider = _malformed_first(demo_app, "repeat-owner")
    # Assert
    (again,) = turn_records().get().rounds[0]["repeats"]
    assert (again["added"], provider.requests[1]["messages"][-1]) == (note, note)


def test_a_repeat_that_cannot_be_recorded_is_not_sent(demo_app):
    # Arrange: the record is lost after the first request arrived.
    def lose():
        turn_records().delete()

    # Act
    provider = _malformed_first(demo_app, "repeat-lost", lose)
    # Assert
    assert len(provider.requests) == 1


# --- failures and interruptions -------------------------------------------------


def test_a_provider_error_is_recorded_as_failed(person):
    # Arrange
    prompt = "will fail"
    # Act
    with HeldProvider(status=500) as provider:
        _text_turn(person, provider, prompt)
    # Assert
    assert list(turn_records().values_list("prompt", "status", "error")) == [
        ("will fail", "failed", "unavailable")
    ]


def test_a_provider_error_is_recorded_on_the_non_streaming_endpoint(demo_app):
    # Arrange
    user, _project, _root = _user_project(demo_app, "failing-owner")
    page = {"page": f"/apps/{PACKAGE}/", "project_slug": "failing-owner/survey"}
    # Act
    with HeldProvider(status=500) as provider:
        with destination(provider.base, record_turns=True) as chosen:
            post(signed_in(user), chosen, stream=False, context=page)
    # Assert
    record = turn_records().get()
    assert (record.status, record.rounds[0]["error"]) == ("failed", "unavailable 500")


def test_leaving_during_a_streamed_reply_keeps_what_had_arrived(person):
    # Arrange
    client = signed_in(person)
    with HeldProvider("first words", hold=True) as provider:
        with destination(provider.base, record_turns=True, tools=False) as chosen:
            # Act
            async_to_sync(leave_mid_turn)(client, chosen, provider, seen=b"first words")
    # Assert
    assert list(turn_records().values_list("status", "reply")) == [
        ("interrupted", "first words")
    ]


def test_a_reply_that_arrives_after_the_user_left_is_recorded(demo_app):
    # Arrange: tools are offered, so the reply comes in one piece, late.
    user, _project, _root = _user_project(demo_app, "leaving-owner")
    with HeldProvider("late reply", hold=True) as provider:
        with destination(provider.base, record_turns=True) as chosen:
            # Act
            async_to_sync(leave_mid_turn)(signed_in(user), chosen, provider)
    # Assert
    record = turn_records().get()
    assert (record.status, record.rounds[0]["reply"]["content"]) == (
        "interrupted",
        "late reply",
    )


# --- what the stored text is ----------------------------------------------------


def test_a_secret_is_masked_and_the_record_says_so(person):
    # Arrange
    prompt = f"my key is {SECRET}"
    # Act
    with HeldProvider() as provider:
        _text_turn(person, provider, prompt)
    # Assert
    record = turn_records().get()
    stored = json.dumps([record.prompt, record.rounds])
    assert (SECRET in stored, record.masked) == (False, True)


def test_a_long_prompt_is_recorded_whole(person):
    # Arrange
    prompt = "word " * 5000 + "end"
    # Act
    with HeldProvider() as provider:
        _text_turn(person, provider, prompt)
    # Assert
    assert turn_records().get().prompt == prompt


def test_an_attached_image_is_kept_as_sent(person):
    # Arrange
    attached = [{"mime": "image/png", "base64": PNG}]
    # Act
    with HeldProvider() as provider:
        _text_turn(person, provider, attachments=attached)
    # Assert
    record = turn_records().get()
    part = record.rounds[0]["messages"][-1]["content"][1]["image_url"]["url"]
    digest = part.removeprefix("[image sha256:").removesuffix("]")
    assert record.images[digest] == f"data:image/png;base64,{PNG}"


def test_a_nul_character_does_not_stop_the_turn(person):
    # Arrange: PostgreSQL cannot store it.
    prompt = "a\x00b"
    # Act
    with HeldProvider() as provider:
        _text_turn(person, provider, prompt)
    # Assert
    assert list(turn_records().values_list("prompt", "status")) == [
        ("a�b", "completed")
    ]


# --- it stays --------------------------------------------------------------------


def test_deleting_the_conversation_keeps_the_record(person):
    # Arrange
    session = ChatSession.objects.create(user=person, title="t")
    ChatMessage.objects.create(session=session, role="user", text="hello")
    client = signed_in(person)
    with HeldProvider() as provider:
        _text_turn(person, provider)
    # Act
    client.delete(reverse("llm_app:api_session_detail", args=[session.id]))
    # Assert
    assert (ChatSession.objects.count(), turn_records().count()) == (0, 1)


# EOF
