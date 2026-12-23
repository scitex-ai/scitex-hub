"""/api/v1/hub/push-subscriptions: add, list, test and remove one's devices."""

from __future__ import annotations

import json

import pytest
from django.test import Client

from apps.infra.hub_api._push_subscriptions import MAX_DEVICES
from apps.infra.push_app.models import PushSubscription
from tests.mfa_session import force_login_with_mfa

pytestmark = pytest.mark.django_db
API = "/api/v1/hub/push-subscriptions"


@pytest.fixture
def post():
    count = iter(range(1000))

    def post(user, url=API, language="en", **body):
        client = Client()
        force_login_with_mfa(client, user)
        client.cookies["django_language"] = language
        return client.post(
            url,
            json.dumps(body),
            content_type="application/json",
            headers={"Idempotency-Key": f"k-{next(count)}"},
        )

    return post


@pytest.fixture
def subscription(push_service, phone):
    return {"endpoint": f"{push_service.origin}/new", **phone.keys}


def test_a_browser_adds_itself(post, person, subscription):
    # Arrange
    # Act
    response = post(person, label="iPhone", **subscription)
    # Assert
    assert (response.status_code, response.json()["data"]["label"]) == (201, "iPhone")


def test_the_answer_does_not_show_the_address(post, person, subscription):
    # Arrange
    # Act
    response = post(person, **subscription)
    # Assert
    assert subscription["endpoint"] not in response.content.decode()


def test_the_same_browser_stays_one_device(post, person, subscription):
    # Arrange
    post(person, **subscription)
    # Act
    post(person, **subscription)
    # Assert
    assert PushSubscription.objects.count() == 1


def test_a_device_follows_the_account_that_uses_it(
    post, person, administrator, subscription
):
    # Arrange
    post(person, **subscription)
    # Act
    post(administrator, **subscription)
    # Assert
    assert [d.user for d in PushSubscription.objects.all()] == [administrator]


def test_a_device_keeps_the_language_of_the_page(post, person, subscription):
    # Arrange
    # Act
    post(person, language="ja", **subscription)
    # Assert
    assert PushSubscription.objects.get().language == "ja"


def test_an_address_that_is_no_push_service_is_refused(post, person, subscription):
    # Arrange
    subscription["endpoint"] = "https://169.254.169.254/latest/"
    # Act
    response = post(person, **subscription)
    # Assert
    assert (response.status_code, response.json()["code"]) == (
        400,
        "hub.push_endpoint",
    )


@pytest.mark.parametrize("field", ["p256dh", "auth"])
def test_a_key_that_is_none_is_refused(post, person, subscription, field):
    # Arrange
    subscription[field] = "bm8"
    # Act
    response = post(person, **subscription)
    # Assert
    assert (response.status_code, PushSubscription.objects.count()) == (400, 0)


def test_the_number_of_devices_has_a_limit(post, person, subscription, add_device):
    # Arrange
    for n in range(MAX_DEVICES):
        add_device(person, f"/{n}")
    # Act
    response = post(person, **subscription)
    # Assert
    assert (response.status_code, response.json()["code"]) == (
        409,
        "hub.push_device_limit",
    )


def test_without_a_key_no_device_is_added(post, person, subscription, push_site):
    # Arrange
    push_site.PUSH_VAPID_PRIVATE_KEY = ""
    # Act
    response = post(person, **subscription)
    # Assert
    assert (response.status_code, response.json()["code"]) == (503, "hub.push_off")


def test_a_test_notification_reaches_the_device(
    post, person, add_device, push_service, phone
):
    # Arrange
    device = add_device(person)
    # Act
    post(person, f"{API}/{device.public_id}/test")
    # Assert
    assert (
        phone.read(push_service.received[0][2])["body"]
        == "Notifications work on this device."
    )


def test_a_list_holds_only_the_callers_devices(
    client, person, administrator, add_device
):
    # Arrange
    mine = add_device(person, "/mine")
    add_device(administrator, "/other")
    client.force_login(person)
    # Act
    rows = client.get(API).json()["data"]
    # Assert
    assert [row["id"] for row in rows] == [str(mine.public_id)]


def test_a_device_is_removed(client, person, add_device):
    # Arrange
    device = add_device(person)
    client.force_login(person)
    # Act
    response = client.delete(
        f"{API}/{device.public_id}", headers={"Idempotency-Key": "k"}
    )
    # Assert
    assert (response.status_code, PushSubscription.objects.count()) == (204, 0)


@pytest.mark.parametrize("name", ["another person's", "no id"])
def test_a_device_of_another_person_is_not_found(
    client, person, administrator, add_device, name
):
    # Arrange
    other = add_device(administrator)
    client.force_login(person)
    ident = other.public_id if name != "no id" else "x"
    # Act
    response = client.delete(f"{API}/{ident}", headers={"Idempotency-Key": "k"})
    # Assert
    assert (response.status_code, PushSubscription.objects.count()) == (404, 1)


def test_a_visitor_cannot_add_a_device(client, subscription):
    # Arrange
    # Act
    response = client.post(
        API,
        json.dumps(subscription),
        content_type="application/json",
        headers={"Idempotency-Key": "k"},
    )
    # Assert
    assert response.status_code == 401
