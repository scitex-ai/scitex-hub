"""Reading turn records: the export holds everything sent, every reading is on
record in the Hub's own table, and the list tells nothing about the content.
"""

import json
from contextlib import suppress

import pytest
from django.apps import apps
from django.contrib import admin
from django.contrib.admin.options import IncorrectLookupParameters
from django.contrib.auth.models import User
from django.core.exceptions import SuspiciousOperation

from tests.apps.llm_app.restricted_destination import (
    HeldProvider,
    destination,
    post,
    signed_in,
    turn_records,
)
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import _stream
from tests.apps.llm_app.test_assistant_restricted_admin import _request, _staff

pytestmark = pytest.mark.django_db(transaction=True)
HIDDEN = "the words only the pane showed"


def _records_page():
    return admin.site._registry[apps.get_model("llm_app", "AssistantTurnRecord")]


def _accesses(*fields):
    rows = apps.get_model("llm_app", "AssistantRecordAccess").objects
    return list(rows.order_by("pk").values_list(*fields))


@pytest.fixture
def two_turns():
    """The second turn sends the text the first one was shown with."""
    user = User.objects.create_user("showing-person")
    with HeldProvider("ok") as provider:
        with destination(provider.base, record_turns=True, tools=False) as chosen:
            client = signed_in(user)
            _stream(post(client, chosen, "innocent", shown_prompt=HIDDEN))
            history = [{"role": "user", "text": HIDDEN}]
            _stream(post(client, chosen, "second", history=history))
    return list(turn_records())


@pytest.fixture
def reader():
    return _staff("view_assistantturnrecord", "export_assistantturnrecord")


def _export(reader, records) -> list[dict]:
    answer = _records_page().export(_request(reader), records)
    return [json.loads(line) for line in answer.content.decode().splitlines()]


@pytest.mark.parametrize("position", [0, 1])
def test_an_export_of_one_record_shows_all_that_was_sent(two_turns, reader, position):
    # Arrange
    record = two_turns[position]
    # Act
    (row,) = _export(reader, turn_records().filter(pk=record.pk))
    # Assert
    assert HIDDEN in json.dumps(row, ensure_ascii=False)


def test_a_records_page_shows_its_own_texts(two_turns, reader):
    # Arrange
    record = two_turns[0]
    # Act
    page = _records_page().change_view(_request(reader), str(record.pk)).render()
    # Assert
    assert HIDDEN in page.content.decode()


def test_a_reading_names_the_reader_the_record_and_the_person(two_turns, reader):
    # Arrange
    record = two_turns[0]
    # Act
    _records_page().change_view(_request(reader), str(record.pk)).render()
    # Assert
    assert _accesses("reader_id", "reader_name", "action", "turn_id", "person_id") == [
        (reader.pk, "admin-reader", "viewed", record.turn_id, record.user_id)
    ]


def test_a_text_shown_from_another_turn_is_logged_for_that_turn(two_turns, reader):
    # Arrange
    first, second = two_turns
    # Act
    _export(reader, turn_records().filter(pk=second.pk))
    # Assert
    assert _accesses("action", "turn_id") == [
        ("exported", second.turn_id),
        ("shown", first.turn_id),
    ]


def test_the_log_stays_when_the_readers_account_is_deleted(two_turns, reader):
    # Arrange
    _export(reader, turn_records())
    before = _accesses("reader_name", "turn_id")
    # Act
    reader.delete()
    # Assert
    assert (_accesses("reader_name", "turn_id"), len(before)) == (before, 2)


def test_nobody_can_change_or_delete_the_log():
    # Arrange
    boss = User.objects.create_superuser("log-boss", "b@example.com", "x")
    page = admin.site._registry[apps.get_model("llm_app", "AssistantRecordAccess")]
    # Act
    may = [
        page.has_add_permission(_request(boss)),
        page.has_change_permission(_request(boss)),
        page.has_delete_permission(_request(boss)),
    ]
    # Assert
    assert may == [False, False, False]


@pytest.mark.parametrize(
    "lookup",
    [
        "prompt__contains",
        "reply__icontains",
        "rounds__contains",
        "texts__text__contains",
    ],
)
def test_a_filter_cannot_ask_whether_a_record_holds_a_text(two_turns, reader, lookup):
    # Arrange
    page, counts = _records_page(), []
    # Act
    for text in ("innocent", "not in it"):
        with suppress(SuspiciousOperation, IncorrectLookupParameters):
            request = _request(reader, **{lookup: text})
            counts.append(page.get_changelist_instance(request).result_count)
    # Assert
    assert counts == []


def test_the_list_shows_none_of_the_content(two_turns, reader):
    # Arrange
    page = _records_page()
    # Act
    answer = page.changelist_view(_request(reader)).render()
    # Assert
    shown = answer.content.decode()
    assert ("showing-person" in shown, "innocent" in shown) == (True, False)


# EOF
