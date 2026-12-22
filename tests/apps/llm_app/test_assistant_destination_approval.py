"""A destination with ``"requires_approval": true`` is closed to everyone.

Only a person whose three points were confirmed and whom a reviewer approved
sees it or can send to it, checked on every request. Real users, the Hub's
endpoints and a real provider server.
"""

from contextlib import suppress
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.infra.llm_app.assistant import destinations
from tests.apps.llm_app.restricted_destination import (
    HeldProvider,
    approvals,
    approve,
    destination,
    listed,
    post,
    signed_in,
)
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import _stream

pytestmark = pytest.mark.django_db(transaction=True)
POINTS = (
    "nationality_confirmed",
    "residence_confirmed",
    "not_specific_category_confirmed",
)


@pytest.fixture
def provider():
    with HeldProvider("from the restricted model") as server:
        yield server


@pytest.fixture
def closed(provider):
    """The closed destination's id."""
    with destination(provider.base, requires_approval=True, tools=False) as chosen:
        yield chosen


def _refusal(user, chosen, provider, *, stream=True):
    """Status, category and the number of requests that left."""
    answer = post(signed_in(user), chosen, stream=stream)
    return answer.status_code, answer.json()["category"], len(provider.requests)


@pytest.mark.parametrize("stream", [True, False])
def test_an_unapproved_person_is_refused(closed, provider, stream):
    # Arrange
    user = User.objects.create_user("not-approved")
    # Act
    refusal = _refusal(user, closed, provider, stream=stream)
    # Assert
    assert refusal == (403, "approval_required", 0)


def test_an_unapproved_person_does_not_see_the_destination(
    closed, default_destination, provider
):
    # Arrange
    default_destination(provider.base)
    client = signed_in(User.objects.create_user("sees-nothing"))
    # Act
    labels = listed(client)
    # Assert
    assert labels == ["Default · default-model"]


def test_a_new_account_has_no_access(closed):
    # Arrange: someone else is approved.
    approve(User.objects.create_user("approved-before"), closed)
    # Act
    newcomer = User.objects.create_user("just-signed-up")
    # Assert
    assert [e.id for e in destinations.catalog(newcomer)] == []


@pytest.mark.parametrize("role", ["is_staff", "is_superuser"])
def test_unapproved_staff_are_not_offered_it(closed, role):
    # Arrange
    staff = User.objects.create_user("unapproved-staff", **{role: True})
    # Act
    offered = destinations.catalog(staff)
    # Assert
    assert offered == []


def test_unapproved_staff_are_refused(closed):
    # Arrange
    from apps.infra.llm_app.views.chat_destination import managed_entry

    staff = User.objects.create_user("refused-staff", is_staff=True)
    # Act
    entry, answer = managed_entry(closed, staff)
    # Assert
    assert (entry, answer.status_code) == (None, 403)


def test_the_staff_list_of_an_entry_does_not_replace_approval(provider):
    # Arrange
    user = User.objects.create_user("listed-tester")
    flags = {"staff_only": True, "users": ["listed-tester"], "requires_approval": True}
    with destination(provider.base, **flags):
        # Act
        offered = destinations.catalog(user)
    # Assert
    assert offered == []


def test_an_approved_person_can_use_it(closed):
    # Arrange
    user = User.objects.create_user("approved-person")
    approve(user, closed)
    # Act
    events = _stream(post(signed_in(user), closed))
    # Assert
    assert [e["text"] for e in events if e["type"] == "chunk"] == [
        "from the restricted model"
    ]


def test_a_revocation_holds_from_the_next_request(closed, provider):
    # Arrange: the first request went through.
    user = User.objects.create_user("revoked-person")
    approval = approve(user, closed)
    _stream(post(signed_in(user), closed))
    # Act
    approval.revoke(approval.reviewed_by)
    # Assert
    assert _refusal(user, closed, provider) == (403, "approval_required", 1)


def test_an_expired_approval_is_refused(closed, provider):
    # Arrange
    user = User.objects.create_user("expired-person")
    approve(user, closed, expires_at=timezone.now() - timedelta(seconds=1))
    # Act
    refusal = _refusal(user, closed, provider)
    # Assert
    assert refusal == (403, "approval_required", 0)


def test_an_approval_holds_until_its_end_date(closed):
    # Arrange
    user = User.objects.create_user("until-tomorrow")
    approve(user, closed, expires_at=timezone.now() + timedelta(days=1))
    # Act
    offered = [e.id for e in destinations.catalog(user)]
    # Assert
    assert offered == [closed]


def test_an_approval_for_another_destination_does_not_count(closed, provider):
    # Arrange
    user = User.objects.create_user("approved-elsewhere")
    approve(user, "0" * 64)
    # Act
    refusal = _refusal(user, closed, provider)
    # Assert
    assert refusal == (403, "approval_required", 0)


@pytest.mark.parametrize("missing", POINTS)
def test_approval_needs_every_point_confirmed(missing):
    # Arrange
    user = User.objects.create_user("two-of-three")
    points = {name: name != missing for name in POINTS}
    approval = approvals().create(user=user, destination_id="d", **points)
    # Act
    with suppress(ValidationError):
        approval.approve(user)
    # Assert
    assert approvals().get().status == "pending"


def test_the_database_refuses_an_approval_without_the_points():
    # Arrange
    user = User.objects.create_user("forced")
    approvals().create(user=user, destination_id="d")
    # Act
    with suppress(IntegrityError), transaction.atomic():
        approvals().update(status="approved", reviewed_at=timezone.now())
    # Assert
    assert approvals().get().status == "pending"


def test_approving_records_the_reviewer():
    # Arrange
    user = User.objects.create_user("reviewed")
    # Act
    approve(user, "d")
    # Assert
    approval = approvals().get()
    assert (approval.reviewed_by.username, approval.reviewed_at is not None) == (
        "reviewer-of-reviewed",
        True,
    )


def test_the_same_model_listed_as_the_default_is_closed_too(
    provider, default_destination
):
    # Arrange
    user = User.objects.create_user("through-the-default")
    default_destination(provider.base, model="restricted-model")
    # Act
    with destination(provider.base, requires_approval=True):
        offered = destinations.catalog(user)
    # Assert
    assert offered == []


# EOF
