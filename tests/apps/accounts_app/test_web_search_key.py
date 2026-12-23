"""A user keeps an own web search key: encrypted, and never shown again."""

import os
import threading
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse
from scitex_web.search import ENDPOINT_ENV

from apps.infra.integrations_app.models import IntegrationConnection
from apps.infra.integrations_app.web_search_key import key_of, save_key
from apps.infra.spend_app.credits.rates import operation_fee_for

KEY = "BSA-test-0123456789abcdef"


class _Brave(BaseHTTPRequestHandler):
    """A search service on this machine that answers every key with one status."""

    def do_GET(self):
        self.server.keys.append(self.headers.get("X-Subscription-Token"))
        self.send_response(self.server.status)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *_args):
        pass


@pytest.fixture(autouse=True)
def brave():
    server = HTTPServer(("127.0.0.1", 0), _Brave)
    server.status, server.keys = 200, []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    before = os.environ.get(ENDPOINT_ENV)
    os.environ[ENDPOINT_ENV] = f"http://127.0.0.1:{server.server_port}/"
    yield server
    if before is None:
        del os.environ[ENDPOINT_ENV]
    else:
        os.environ[ENDPOINT_ENV] = before
    server.shutdown()
    server.server_close()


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


def test_a_pasted_key_is_tried_once(client, brave):
    # Arrange
    # Act
    _post(client, key=KEY)
    # Assert
    assert brave.keys == [KEY]


@pytest.mark.parametrize("status", [401, 403, 422])
def test_a_refused_key_leaves_the_old_one(client, user, brave, status):
    # Arrange
    save_key(user, KEY)
    brave.status = status
    # Act
    _post(client, key=KEY[::-1])
    # Assert
    assert key_of(user) == KEY


@pytest.mark.parametrize("status", [429, 500, 503])
def test_a_key_is_kept_when_the_service_does_not_refuse_it(client, user, brave, status):
    # Arrange
    brave.status = status
    # Act
    _post(client, key=KEY)
    # Assert
    assert key_of(user) == KEY


@pytest.mark.parametrize(
    "status, words",
    [(200, "works and was saved"), (422, "refused this key"), (500, "is not tested")],
)
def test_the_page_says_what_the_trial_found(client, brave, status, words):
    # Arrange
    brave.status = status
    # Act
    answer = client.post(
        reverse("accounts_app:web_search_key"),
        {"key": KEY},
        follow=True,
        HTTP_ACCEPT_LANGUAGE="en",
    )
    # Assert
    assert words in answer.content.decode()
