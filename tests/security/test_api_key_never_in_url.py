"""An API key is accepted from a header only, never from a URL.

URLs are written to access logs, proxy logs and browser history, so a key in
one leaks. The public scholar search refuses ``?api_key=`` with 400 and reads
the key from ``X-SciTeX-API-Key`` or ``Authorization: Bearer``; the comms
WebSocket refuses ``?token=`` and reads the key from the handshake's
``Authorization`` header. Real keys, real database.
"""

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.http import JsonResponse
from django.test import RequestFactory

from apps.infra.accounts_app.models import APIKey
from apps.workspace.comms_app.consumers.comms_consumer import CommsConsumer
from apps.workspace.comms_app.models import Participant
from apps.workspace.scholar_app.api.public_search_utils import rate_limit

pytestmark = [pytest.mark.security, pytest.mark.django_db]


@rate_limit
def _probe(request):
    return JsonResponse({"ok": True})


@pytest.fixture
def raw_key():
    user = User.objects.create_user(username="url-key-owner", password=None)
    _key, raw = APIKey.create_key(user=user, name="url-key")
    return raw


@pytest.fixture
def agent_key():
    user = User.objects.create_user(username="ws-agent-owner", password=None)
    key, raw = APIKey.create_key(user=user, name="ws-agent")
    Participant.objects.create(
        participant_type="agent",
        agent_name="ws-agent",
        display_name="ws-agent",
        api_key=key,
    )
    return raw


def _consumer(query=b"", headers=()):
    consumer = CommsConsumer()
    consumer.scope = {
        "query_string": query,
        "headers": list(headers),
        "client": ("198.51.100.20", 5000),
        "user": None,
    }
    return consumer


def test_search_refuses_a_key_in_the_url(raw_key):
    # Arrange
    request = RequestFactory().get("/api/v1/scholar/search/", {"api_key": raw_key})
    # Act
    response = _probe(request)
    # Assert
    assert response.status_code == 400


def test_search_refusal_does_not_echo_the_key(raw_key):
    # Arrange
    request = RequestFactory().get("/api/v1/scholar/search/", {"api_key": raw_key})
    # Act
    body = _probe(request).content.decode()
    # Assert
    assert raw_key not in body


def test_search_accepts_the_key_header(raw_key):
    # Arrange
    request = RequestFactory().get(
        "/api/v1/scholar/search/", HTTP_X_SCITEX_API_KEY=raw_key
    )
    # Act
    response = _probe(request)
    # Assert
    assert response["X-RateLimit-KeyType"] == "user"


def test_search_accepts_a_bearer_key(raw_key):
    # Arrange
    request = RequestFactory().get(
        "/api/v1/scholar/search/", HTTP_AUTHORIZATION=f"Bearer {raw_key}"
    )
    # Act
    response = _probe(request)
    # Assert
    assert response["X-RateLimit-KeyType"] == "user"


def test_websocket_refuses_a_key_in_the_url(agent_key):
    # Arrange
    consumer = _consumer(query=f"token={agent_key}".encode())
    # Act
    participant = async_to_sync(consumer._resolve_participant)()
    # Assert
    assert participant is None


@pytest.mark.django_db(transaction=True)
def test_websocket_accepts_the_handshake_header(agent_key):
    # Arrange
    consumer = _consumer(headers=[(b"authorization", f"Bearer {agent_key}".encode())])
    # Act
    participant = async_to_sync(consumer._resolve_participant)()
    # Assert
    assert participant is not None
