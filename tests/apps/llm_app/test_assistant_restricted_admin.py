"""The admin of approvals and turn records, and how long records stay.

Real admin classes, users with real Django permissions, real rows.
"""

import json
import logging
from contextlib import suppress
from datetime import timedelta

import pytest
from django.apps import apps
from django.conf import settings
from django.contrib import admin
from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission, User
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError
from django.test import Client, RequestFactory, override_settings
from django.urls import reverse
from django.utils import timezone

from tests.apps.llm_app.restricted_destination import (
    approvals,
    turn_records,
    without_table,
)

pytestmark = pytest.mark.django_db


def _page(model_name: str):
    return admin.site._registry[apps.get_model("llm_app", model_name)]


def _records_page():
    return _page("AssistantTurnRecord")


def _staff(*codenames) -> User:
    user = User.objects.create_user("admin-reader", is_staff=True)
    user.user_permissions.set(Permission.objects.filter(codename__in=codenames))
    return User.objects.get(pk=user.pk)


def _request(user, **query):
    request = RequestFactory().get("/admin/", query)
    request.user, request.session = user, {}
    request._messages = FallbackStorage(request)
    return request


def _record(username="outside-person", user_id=4242, **fields):
    values = {
        "destination_id": "d" * 64,
        "destination_label": "Restricted",
        "provider": "Campus",
        "model": "m",
        "api_base": "http://campus.example/v1",
        "prompt": "a question",
        "status": "completed",
    }
    return turn_records().create(username=username, user_id=user_id, **values | fields)


def _pending(**points):
    user = User.objects.create_user("applicant")
    return approvals().create(user=user, destination_id="d", **points)


ALL_POINTS = {
    "nationality_confirmed": True,
    "residence_confirmed": True,
    "not_specific_category_confirmed": True,
}


# --- approvals ------------------------------------------------------------------


def test_the_approve_action_stamps_the_reviewer():
    # Arrange
    _pending(**ALL_POINTS)
    reviewer = _staff("approve_assistantdestinationapproval")
    # Act
    page = _page("AssistantDestinationApproval")
    page.approve(_request(reviewer), approvals().all())
    # Assert
    approval = approvals().get()
    assert (approval.status, approval.reviewed_by) == ("approved", reviewer)


def test_the_approve_action_refuses_an_unconfirmed_point():
    # Arrange
    _pending(**ALL_POINTS | {"residence_confirmed": False})
    reviewer = _staff("approve_assistantdestinationapproval")
    # Act
    page = _page("AssistantDestinationApproval")
    page.approve(_request(reviewer), approvals().all())
    # Assert
    assert approvals().get().status == "pending"


def test_the_revoke_action_revokes():
    # Arrange
    reviewer = _staff("approve_assistantdestinationapproval")
    _pending(**ALL_POINTS).approve(reviewer)
    # Act
    page = _page("AssistantDestinationApproval")
    page.revoke(_request(reviewer), approvals().all())
    # Assert
    assert approvals().get().status == "revoked"


def test_approve_and_revoke_need_their_own_permission():
    # Arrange
    staff = _staff(
        "view_assistantdestinationapproval", "change_assistantdestinationapproval"
    )
    # Act
    offered = _page("AssistantDestinationApproval").get_actions(_request(staff))
    # Assert
    assert {"approve", "revoke"} & set(offered) == set()


def test_an_approved_row_cannot_be_edited_in_place():
    # Arrange
    approval = _pending(**ALL_POINTS)
    approval.approve(approval.user)
    # Act
    page = _page("AssistantDestinationApproval")
    locked = page.get_readonly_fields(_request(approval.user), approval)
    # Assert
    assert {"user", "destination_id", "status", "expires_at", *ALL_POINTS} <= set(
        locked
    )


# --- turn records ----------------------------------------------------------------


def test_staff_without_the_permission_cannot_open_the_records():
    # Arrange
    request = _request(_staff())
    # Act
    open_list = _records_page().changelist_view
    # Assert
    with pytest.raises(PermissionDenied):
        open_list(request)


def test_nobody_can_change_or_delete_a_record():
    # Arrange
    root = User.objects.create_superuser("root-admin")
    page, request = _records_page(), _request(root)
    # Act
    allowed = (
        page.has_add_permission(request),
        page.has_change_permission(request),
        page.has_delete_permission(request),
    )
    # Assert
    assert allowed == (False, False, False)


@pytest.mark.parametrize(
    "query",
    [
        {"q": "outside-person"},
        {"q": "4242"},
        {"q": "Restricted outside"},
        {"started_at__year": "2026", "started_at__month": "5"},
    ],
)
def test_records_are_found_by_person_destination_and_date(query):
    # Arrange
    may = timezone.now().replace(year=2026, month=5, day=10)
    wanted = _record(started_at=may)
    _record(
        "someone-else", 7, destination_label="Other", started_at=may.replace(year=2025)
    )
    reader = _staff("view_assistantturnrecord")
    # Act
    page = _records_page()
    found = page.get_changelist_instance(_request(reader, **query)).queryset
    # Assert
    assert list(found) == [wanted]


def test_opening_a_record_is_logged():
    # Arrange
    record = _record()
    reader = _staff("view_assistantturnrecord")
    # Act
    _records_page().change_view(_request(reader), str(record.pk)).render()
    # Assert
    assert list(
        LogEntry.objects.values_list("user", "object_id", "change_message")
    ) == [(reader.pk, str(record.pk), "Viewed.")]


def test_an_opened_record_shows_what_was_entered():
    # Arrange
    record = _record(rounds=[{"messages": [{"role": "user", "content": "<b>質問"}]}])
    reader = _staff("view_assistantturnrecord")
    # Act
    answer = _records_page().change_view(_request(reader), str(record.pk)).render()
    # Assert
    assert "&lt;b&gt;質問" in answer.content.decode()


def test_the_export_holds_the_whole_record():
    # Arrange
    _record(reply="an answer")
    reader = _staff("view_assistantturnrecord", "export_assistantturnrecord")
    # Act
    answer = _records_page().export(_request(reader), turn_records().all())
    # Assert
    row = json.loads(answer.content)
    assert (row["prompt"], row["reply"]) == ("a question", "an answer")


def test_an_export_is_logged():
    # Arrange
    _record()
    reader = _staff("view_assistantturnrecord", "export_assistantturnrecord")
    # Act
    _records_page().export(_request(reader), turn_records().all())
    # Assert
    assert list(LogEntry.objects.values_list("user", "change_message")) == [
        (reader.pk, "Exported.")
    ]


def test_exporting_needs_its_own_permission():
    # Arrange
    reader = _staff("view_assistantturnrecord")
    # Act
    offered = _records_page().get_actions(_request(reader))
    # Assert
    assert "export" not in offered


# --- one year, then gone; the account does not matter ------------------------------


def _purge() -> int:
    from apps.infra.llm_app.tasks import purge_old_turn_records

    return purge_old_turn_records()


def test_a_record_is_deleted_after_a_year():
    # Arrange
    _record(started_at=timezone.now() - timedelta(days=365))
    # Act
    _purge()
    # Assert
    assert turn_records().count() == 0


def test_a_record_is_not_deleted_before_a_year():
    # Arrange
    _record(started_at=timezone.now() - timedelta(days=365) + timedelta(minutes=5))
    # Act
    _purge()
    # Assert
    assert turn_records().count() == 1


@override_settings(SCITEX_HUB_ASSISTANT_TURN_RECORD_RETENTION_DAYS=30)
def test_the_period_is_a_setting():
    # Arrange
    _record(started_at=timezone.now() - timedelta(days=31))
    recent = _record(started_at=timezone.now() - timedelta(days=29))
    # Act
    _purge()
    # Assert
    assert list(turn_records()) == [recent]


def test_a_record_is_deleted_by_its_own_start_not_the_persons_last_use():
    # Arrange
    _record(started_at=timezone.now() - timedelta(days=366))
    yesterday = _record(started_at=timezone.now() - timedelta(days=1))
    # Act
    _purge()
    # Assert
    assert list(turn_records()) == [yesterday]


@pytest.mark.django_db(transaction=True)
def test_the_scheduled_task_deletes_expired_records():
    # Arrange: the task as beat sends it, by name, from the worker's registry.
    from config.celery_app import app

    app.loader.import_default_modules()
    (entry,) = [
        entry
        for name, entry in settings.CELERY_BEAT_SCHEDULE.items()
        if name == "assistant-turn-records-retention-purge"
    ]
    _record(started_at=timezone.now() - timedelta(days=366))
    # Act
    app.tasks[entry["task"]].apply()
    # Assert
    assert turn_records().count() == 0


def test_the_purge_can_run_again():
    # Arrange
    _record(started_at=timezone.now() - timedelta(days=366))
    # Act
    deleted = [_purge(), _purge()]
    # Assert
    assert deleted == [1, 0]


@pytest.mark.django_db(transaction=True)
def test_a_failed_purge_is_logged_as_an_error(caplog):
    # Arrange: the table is really missing.
    missing = "AssistantTurnRecord"
    # Act
    with without_table(missing), suppress(DatabaseError):
        _purge()
    # Assert
    assert "NOT deleted" in " ".join(
        r.getMessage() for r in caplog.records if r.levelno == logging.ERROR
    )


def test_an_expired_record_is_not_listed_before_the_purge():
    # Arrange
    _record(started_at=timezone.now() - timedelta(days=366))
    reader = _staff("view_assistantturnrecord")
    # Act
    found = _records_page().get_changelist_instance(_request(reader)).queryset
    # Assert
    assert list(found) == []


def test_an_expired_record_cannot_be_opened_before_the_purge():
    # Arrange
    expired = _record(started_at=timezone.now() - timedelta(days=366))
    reader = _staff("view_assistantturnrecord")
    # Act
    record = _records_page().get_object(_request(reader), str(expired.pk))
    # Assert
    assert record is None


def test_an_expired_record_is_not_exported_before_the_purge():
    # Arrange
    _record(started_at=timezone.now() - timedelta(days=366))
    reader = _staff("view_assistantturnrecord", "export_assistantturnrecord")
    # Act
    answer = _records_page().export(_request(reader), turn_records().all())
    # Assert
    assert answer.content == b""


@pytest.fixture
def leaver():
    """A person with one record, whose account can be deleted."""
    user = User.objects.create_user("leaving-person")
    _record(user.username, user.pk)
    return user


def _page_text(user, name="auth_app:delete_account", language="en") -> str:
    client = Client()
    client.cookies["django_language"] = language
    client.force_login(user)
    return client.get(reverse(name)).content.decode()


@pytest.mark.parametrize(
    "route",
    ["auth_app:delete_account", "accounts_app:profile_edit"],
)
def test_the_deletion_pages_say_the_records_stay(leaver, route):
    # Arrange
    sentence = "kept for one year from that use and then deleted automatically"
    # Act
    text = _page_text(leaver, route)
    # Assert
    assert sentence in text


def test_the_deletion_page_says_so_in_japanese(leaver, compiled_catalogs):
    # Arrange
    sentence = "利用の時点から1年間保管した後、自動的に削除します"
    # Act
    text = _page_text(leaver, language="ja")
    # Assert
    assert sentence in text


def test_the_deletion_page_is_unchanged_for_others():
    # Arrange
    user = User.objects.create_user("never-recorded")
    # Act
    text = _page_text(user)
    # Assert
    assert "data-kept-turn-records" not in text


def test_the_approval_row_goes_with_the_account(leaver):
    # Arrange
    approval = approvals().create(user=leaver, destination_id="d", **ALL_POINTS)
    approval.approve(User.objects.create_user("the-reviewer"))
    # Act
    leaver.delete()
    # Assert
    assert (approvals().count(), turn_records().count()) == (0, 1)


def test_the_admin_log_does_not_name_the_person():
    # Arrange
    record = _record()
    # Act
    text = str(record)
    # Assert
    assert record.username not in text


# EOF
