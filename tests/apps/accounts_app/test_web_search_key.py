"""A user keeps an own web search key: encrypted, and never shown again."""

from decimal import Decimal

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.infra.integrations_app.models import IntegrationConnection
from apps.infra.integrations_app.web_search_key import key_of, save_key
from apps.infra.spend_app.credits.rates import operation_fee_for

KEY = "BSA-test-0123456789abcdef"


@pytest.fixture
def user(db):
    return User.objects.create_user(username="key-owner")


@pytest.fixture
def client(user):
    client = Client()
    client.force_login(user)
    return client


def _post(client, **fields):
    return client.post(reverse("accounts_app:web_search_key"), fields)


def test_a_pasted_key_is_kept_for_its_user(client, user):
    # Arrange
    # Act
    _post(client, key=f"  {KEY}\n")
    # Assert
    assert key_of(user) == KEY


def test_the_stored_key_is_encrypted(client, user):
    # Arrange
    _post(client, key=KEY)
    # Act
    stored = IntegrationConnection.objects.get(user=user).api_key
    # Assert
    assert stored and KEY not in stored


def test_the_page_never_shows_the_key(client, user):
    # Arrange
    save_key(user, KEY)
    # Act
    page = client.get(reverse("accounts_app:mcp_tools")).content.decode()
    # Assert
    assert ('data-web-search-key="saved"' in page, KEY in page, KEY[:8] in page) == (
        True,
        False,
        False,
    )


def test_a_new_key_replaces_the_old_one(client, user):
    # Arrange
    save_key(user, KEY)
    # Act
    _post(client, key=KEY[::-1])
    # Assert
    assert key_of(user) == KEY[::-1]


@pytest.mark.parametrize("given", ["", "short", "two words 0123456789", "x" * 201])
def test_what_is_not_a_key_changes_nothing(client, user, given):
    # Arrange
    save_key(user, KEY)
    # Act
    _post(client, key=given)
    # Assert
    assert key_of(user) == KEY


def test_the_key_can_be_removed(client, user):
    # Arrange
    save_key(user, KEY)
    # Act
    _post(client, remove="1")
    # Assert
    assert key_of(user) == ""


def test_another_user_does_not_get_it(client, user):
    # Arrange
    save_key(user, KEY)
    other = User.objects.create_user(username="key-other")
    # Act
    key = key_of(other)
    # Assert
    assert key == ""


def test_signed_out_nobody_changes_a_key(user):
    # Arrange
    save_key(user, KEY)
    # Act
    _post(Client(), remove="1")
    # Assert
    assert key_of(user) == KEY


@pytest.mark.parametrize("own, fee", [(True, "0"), (False, "0.01")])
def test_a_search_on_an_own_key_is_not_charged(user, own, fee):
    # Arrange
    if own:
        save_key(user, KEY)
    event = {
        "operation_id": "web.searches.create",
        "status": 200,
        "payer": "caller",
        "user_id": user.pk,
    }
    # Act
    charged = operation_fee_for(event)
    # Assert
    assert charged == Decimal(fee)


def test_a_failed_search_is_not_charged(user):
    # Arrange
    event = {
        "operation_id": "web.searches.create",
        "status": 503,
        "payer": "caller",
        "user_id": user.pk,
    }
    # Act
    charged = operation_fee_for(event)
    # Assert
    assert charged == Decimal("0")
