"""notify_user reaches a user's devices through a real https push service."""

from __future__ import annotations

import base64
import json
from datetime import timedelta

import pytest
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.infra.push_app.models import PushAnnouncement, PushSubscription
from apps.infra.push_app.services import notify_user
from apps.infra.push_app.tasks import tidy_announcements
from config.celery_app import app

pytestmark = pytest.mark.django_db


@pytest.fixture
def tell(django_capture_on_commit_callbacks):
    """notify_user as a caller outside a transaction sees it."""

    def tell(user, key="event-1", body="Something waits.", url="/apps/", **more):
        with django_capture_on_commit_callbacks(execute=True):
            return notify_user(
                user, title="SciTeX", body=body, url=url, key=key, **more
            )

    return tell


@pytest.fixture
def a_worker_retries():
    """A task that asks for another try gets it, as from a worker."""
    app.conf.task_eager_propagates = False
    yield
    app.conf.task_eager_propagates = True


def test_the_device_can_read_the_message(
    tell, person, add_device, push_service, phone
):
    # Arrange
    add_device(person)
    # Act
    tell(person, tag="waiting")
    # Assert
    assert phone.read(push_service.received[0][2]) == {
        "title": "SciTeX",
        "body": "Something waits.",
        "url": "/apps/",
        "tag": "waiting",
    }


def test_the_message_is_signed_for_that_push_service(
    tell, person, add_device, push_service
):
    # Arrange
    add_device(person)
    # Act
    tell(person)
    claims = push_service.received[0][1]["authorization"].split("t=")[1].split(".")[1]
    read = json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))
    # Assert
    assert (read["aud"], read["sub"]) == (push_service.origin, "mailto:hub@example.com")


def test_every_device_is_told(tell, person, add_device, push_service):
    # Arrange
    add_device(person, "/phone")
    add_device(person, "/laptop")
    # Act
    tell(person)
    # Assert
    assert [r[0] for r in push_service.received] == ["/phone", "/laptop"]


def test_another_person_is_not_told(
    tell, person, administrator, add_device, push_service
):
    # Arrange
    add_device(administrator)
    # Act
    told = tell(person)
    # Assert
    assert (told, push_service.received) == (False, [])


def test_the_same_key_is_announced_once(tell, person, add_device, push_service):
    # Arrange
    add_device(person)
    # Act
    told = [tell(person), tell(person), tell(person, key="event-2")]
    # Assert
    assert (told, len(push_service.received)) == ([True, False, True], 2)


def test_the_text_is_in_the_language_of_the_device(
    tell, person, add_device, push_service, phone, japanese
):
    # Arrange
    add_device(person, language="ja")
    # Act
    tell(person, body=_("A request is waiting for your approval."))
    # Assert
    assert (
        phone.read(push_service.received[0][2])["body"]
        == "承認を待っている依頼があります。"
    )


def test_a_delivery_is_remembered_on_the_device(tell, person, add_device):
    # Arrange
    device = add_device(person)
    # Act
    tell(person)
    device.refresh_from_db()
    # Assert
    assert device.last_success_at is not None


@pytest.mark.parametrize("status", [404, 410])
def test_a_device_that_is_gone_is_forgotten(
    tell, person, add_device, push_service, status
):
    # Arrange
    add_device(person)
    push_service.statuses = [status]
    # Act
    tell(person)
    # Assert
    assert PushSubscription.objects.count() == 0


def test_a_busy_service_is_tried_again(
    tell, person, add_device, push_service, a_worker_retries
):
    # Arrange
    device = add_device(person)
    push_service.statuses = [503, 429, 201]
    # Act
    tell(person)
    device.refresh_from_db()
    # Assert
    assert (len(push_service.received), device.last_success_at is None) == (3, False)


def test_a_service_that_stays_busy_is_given_up_and_the_device_kept(
    tell, person, add_device, push_service, a_worker_retries
):
    # Arrange
    add_device(person)
    push_service.statuses = [503]
    # Act
    tell(person)
    # Assert
    assert (len(push_service.received), PushSubscription.objects.count()) == (4, 1)


def test_a_refusal_is_logged_without_the_address(
    tell, person, add_device, push_service, caplog
):
    # Arrange
    add_device(person, "/secret-address")
    push_service.statuses = [403]
    # Act
    with caplog.at_level("ERROR", logger="scitex"):
        tell(person)
    # Assert
    assert ("HTTP 403" in caplog.text, "secret-address" in caplog.text) == (True, False)


def test_a_redirect_is_not_followed(tell, person, add_device, push_service):
    # Arrange
    add_device(person)
    push_service.statuses = [302]
    # Act
    tell(person)
    # Assert
    assert [r[0] for r in push_service.received] == ["/device"]


def test_a_stored_address_outside_the_list_is_not_called(
    tell, person, add_device, push_service, push_site
):
    # Arrange
    add_device(person)
    push_site.PUSH_SERVICE_HOSTS = ["fcm.googleapis.com"]
    # Act
    tell(person)
    # Assert
    assert push_service.received == []


def test_without_a_key_nothing_is_sent_or_remembered(
    tell, person, add_device, push_site
):
    # Arrange
    add_device(person)
    push_site.PUSH_VAPID_PRIVATE_KEY = ""
    # Act
    told = tell(person)
    # Assert
    assert (told, PushAnnouncement.objects.count()) == (False, 0)


@pytest.mark.parametrize(
    "url", ["https://example.com/", "//example.com/", "/\\example.com", "apps/", ""]
)
def test_a_notification_cannot_lead_to_another_site(tell, person, url):
    # Arrange
    refused = pytest.raises(ValueError, match="a path on this site")
    # Act
    # Assert
    with refused:
        tell(person, url=url)


def test_old_announcements_are_tidied_away(person):
    # Arrange
    for key in ("old", "new"):
        PushAnnouncement.objects.create(user=person, key=key)
    PushAnnouncement.objects.filter(key="old").update(
        created_at=timezone.now() - timedelta(days=31)
    )
    # Act
    tidy_announcements()
    # Assert
    assert [a.key for a in PushAnnouncement.objects.all()] == ["new"]
