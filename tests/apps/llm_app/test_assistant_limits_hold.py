"""Limits hold during a turn, after the period and after deleting the account."""

import os
import subprocess
import sys
from datetime import timedelta

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from apps.infra.llm_app.assistant.approval import only_approved
from apps.infra.llm_app.models import AssistantAccountRule, ChatMessage, ChatSession
from tests.apps.llm_app.assistant_test_api import PACKAGE
from tests.apps.llm_app.restricted_destination import (
    HeldProvider,
    approvals,
    approve,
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
from tests.apps.llm_app.test_assistant_turn_records import _figure_replies

pytestmark = pytest.mark.django_db(transaction=True)
OLD = timedelta(days=366)


# --- the approval, before every request ----------------------------------------------


def _revoke() -> None:
    approvals().update(status="revoked")
    connection.close()  # the provider's own thread


class _RevokedAfterFirst(list):
    """The provider's request list; the approval is revoked with the first one."""

    def append(self, item):
        super().append(item)
        _revoke()


@pytest.mark.parametrize("recorded", [True, False])
def test_an_approval_revoked_during_a_turn_stops_the_next_request(demo_app, recorded):
    # Arrange: the first answer asks for a tool, so a second request would follow.
    user, _project, _root = _user_project(demo_app, "revoked-midway")
    with _Provider(_figure_replies()) as provider:
        provider.requests = _RevokedAfterFirst()
        with destination(
            provider.base, requires_approval=True, record_turns=recorded
        ) as chosen:
            approve(user, chosen)
            # Act
            ref = f"{user.username}/survey"
            context = {"page": f"/apps/{PACKAGE}/", "project_slug": ref}
            events = _stream(post(signed_in(user), chosen, "plot", context=context))
    # Assert
    assert (len(provider.requests), events[-1]["category"]) == (1, "approval_required")


def test_a_repeated_request_after_a_wait_is_checked_too():
    # Arrange: the provider asks to wait; the approval is revoked meanwhile.
    user = User.objects.create_user("revoked-waiting")
    with HeldProvider(status=429) as provider:
        provider.error = {"error": {"message": "try again in 0.1s", "code": "rate"}}
        provider.on_request = lambda _sent: _revoke()
        with destination(provider.base, requires_approval=True, tools=False) as chosen:
            approve(user, chosen)
            # Act
            _stream(post(signed_in(user), chosen))
    # Assert
    assert len(provider.requests) == 1


# --- the period ------------------------------------------------------------------------


@pytest.mark.parametrize("days, starts", [("366", False), ("365", True), ("30", True)])
def test_the_period_can_only_be_shortened(days, starts):
    # Arrange
    env = os.environ | {"SCITEX_HUB_ASSISTANT_TURN_RECORD_RETENTION_DAYS": days}
    code = "import config.settings.settings_chat"
    # Act
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=settings.BASE_DIR,
        env=env,
        capture_output=True,
    )
    # Assert
    assert (done.returncode == 0) is starts


@pytest.fixture
def expired():
    """A shared conversation: an expired recorded message, then a recent one."""
    user = User.objects.create_user("late-purge")
    session = ChatSession.objects.create(user=user, title="old words", is_shared=True)
    for text in ("old words of the person", "recent words"):
        ChatMessage.objects.create(
            session=session, role="user", text=text, recorded_turn=True
        )
    old = ChatMessage.objects.filter(text__startswith="old")
    old.update(created_at=timezone.now() - OLD)
    return session


@pytest.mark.parametrize(
    "name, key",
    [("api_session_messages", "id"), ("api_shared_session", "share_token")],
)
def test_an_expired_message_is_hidden_before_the_purge(expired, name, key):
    # Arrange
    url = reverse(f"llm_app:{name}", args=[getattr(expired, key)])
    # Act
    answer = signed_in(expired.user).get(url).json()
    # Assert
    assert ([m["text"] for m in answer["messages"]], answer["title"]) == (
        ["recent words"],
        "New chat",
    )


def test_the_shared_page_and_the_list_hide_it_too(expired):
    # Arrange
    client = signed_in(expired.user)
    urls = [
        reverse("llm_app:shared_session", args=[expired.share_token]),
        reverse("llm_app:api_sessions"),
    ]
    # Act
    shown = "".join(client.get(url).content.decode() for url in urls)
    # Assert
    assert ("old words" in shown, "recent words" in shown) == (False, True)


def test_a_message_expires_with_its_own_turn(expired):
    # Arrange: saved later than its turn started.
    record = turn_records().create(
        user_id=expired.user_id, username="x", started_at=timezone.now() - OLD
    )
    ChatMessage.objects.update(turn_id=record.turn_id)
    url = reverse("llm_app:api_session_messages", args=[expired.pk])
    # Act
    answer = signed_in(expired.user).get(url).json()
    # Assert
    assert answer["messages"] == []


# --- the account rule --------------------------------------------------------------------


def _deleted(email: str, limited: bool) -> None:
    user = User.objects.create_user("leaving", email=email)
    AssistantAccountRule.objects.create(user=user, only_approved_destinations=limited)
    user.delete()


@pytest.mark.parametrize("limited", [True, False])
def test_a_limit_comes_back_with_the_same_address(limited):
    # Arrange
    _deleted("outside@example.com", limited)
    # Act
    again = User.objects.create_user("returned", email="Outside@Example.com")
    # Assert
    assert only_approved(again) is limited


def test_a_limit_comes_back_when_the_address_is_added_later():
    # Arrange
    _deleted("outside@example.com", True)
    again = User.objects.create_user("returned", email="other@example.com")
    # Act
    again.email = "outside@example.com"
    again.save()
    # Assert
    assert only_approved(again) is True


def test_a_limit_an_administrator_lifts_stays_lifted():
    # Arrange
    _deleted("outside@example.com", True)
    again = User.objects.create_user("returned", email="outside@example.com")
    AssistantAccountRule.objects.filter(user=again).delete()
    # Act
    again.save()
    # Assert
    assert only_approved(again) is False


def test_the_address_itself_is_not_kept():
    # Arrange
    from apps.infra.llm_app.models import AssistantLimitedEmail

    # Act
    _deleted("outside@example.com", True)
    # Assert
    (kept,) = AssistantLimitedEmail.objects.values_list("email_hash", flat=True)
    assert (len(kept), "outside" in kept) == (64, False)


def test_the_kept_code_goes_after_the_period():
    # Arrange
    from apps.infra.llm_app.models import AssistantLimitedEmail
    from apps.infra.llm_app.tasks import purge_old_turn_records

    _deleted("outside@example.com", True)
    AssistantLimitedEmail.objects.update(created_at=timezone.now() - OLD)
    # Act
    purge_old_turn_records()
    # Assert
    assert AssistantLimitedEmail.objects.count() == 0


# EOF
