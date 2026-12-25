"""Every surface that accepts a Hub API key applies the same validity rules.

A key that is revoked, past its expiry, or owned by a deactivated account
must be refused on every surface, not only on the ones that happen to call
``resolve_api_key``. These tests drive the agent-message REST view, the
comms WebSocket resolver and the public scholar search validator with real
keys in the real test database, and pin that a usable key still works on
each, so "refuse everything" cannot pass.
"""

from datetime import timedelta

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.test import RequestFactory, override_settings
from django.utils import timezone

from apps.infra.accounts_app.models import APIKey
from apps.workspace.comms_app.consumers.comms_consumer import CommsConsumer
from apps.workspace.comms_app.models import Participant
from apps.workspace.comms_app.views.messages import AgentSendMessageView
from apps.workspace.scholar_app.api.public_search_utils import validate_api_key

pytestmark = [pytest.mark.security, pytest.mark.django_db]

REFUSED = ["revoked", "expired", "owner-inactive"]
CAMPAIGN = "campaign-value-for-tests"


def _key(state):
    """A raw key in ``state``, bound to an agent participant."""
    user = User.objects.create_user(username=f"owner-{state}", password=None)
    key, raw = APIKey.create_key(user=user, name=state, scopes=["*:read"])
    if state == "revoked":
        key.is_active = False
        key.save(update_fields=["is_active"])
    elif state == "expired":
        key.expires_at = timezone.now() - timedelta(minutes=1)
        key.save(update_fields=["expires_at"])
    elif state == "owner-inactive":
        user.is_active = False
        user.save(update_fields=["is_active"])
    Participant.objects.create(
        participant_type="agent",
        agent_name=f"agent-{state}",
        display_name=f"agent-{state}",
        api_key=key,
    )
    return raw


def _rest(raw):
    request = RequestFactory().post(
        "/apps/comms/api/agent/send/", HTTP_AUTHORIZATION=f"Bearer {raw}"
    )
    return AgentSendMessageView._authenticate_agent(request)


def _websocket(raw):
    return async_to_sync(CommsConsumer()._resolve_agent_participant)(raw)


@pytest.mark.parametrize("state", REFUSED)
def test_agent_message_view_refuses_unusable_key(state):
    # Arrange
    raw = _key(state)
    # Act
    participant = _rest(raw)
    # Assert
    assert participant is None


def test_agent_message_view_accepts_usable_key():
    # Arrange
    raw = _key("usable")
    # Act
    participant = _rest(raw)
    # Assert
    assert participant is not None


# database_sync_to_async closes the connection between calls, which a
# rolled-back test transaction cannot survive; these two use real commits.
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("state", REFUSED)
def test_comms_websocket_refuses_unusable_key(state):
    # Arrange
    raw = _key(state)
    # Act
    participant = _websocket(raw)
    # Assert
    assert participant is None


@pytest.mark.django_db(transaction=True)
def test_comms_websocket_accepts_usable_key():
    # Arrange
    raw = _key("usable")
    # Act
    participant = _websocket(raw)
    # Assert
    assert participant is not None


@pytest.mark.parametrize("state", REFUSED)
def test_public_search_refuses_unusable_key(state):
    # Arrange
    raw = _key(state)
    # Act
    verdict = validate_api_key(raw)
    # Assert
    assert verdict == (False, "invalid")


def test_public_search_accepts_usable_key():
    # Arrange
    raw = _key("usable")
    # Act
    verdict = validate_api_key(raw)
    # Assert
    assert verdict == (True, "user")


@override_settings(SCITEX_HUB_CAMPAIGN_API_KEY=CAMPAIGN)
def test_public_search_accepts_campaign_key():
    # Arrange
    presented = CAMPAIGN
    # Act
    verdict = validate_api_key(presented)
    # Assert
    assert verdict == (True, "campaign")


@override_settings(SCITEX_HUB_CAMPAIGN_API_KEY=CAMPAIGN)
def test_public_search_refuses_near_miss_campaign_key():
    # Arrange
    presented = CAMPAIGN[:-1]
    # Act
    verdict = validate_api_key(presented)
    # Assert
    assert verdict == (False, "invalid")


def test_verify_key_matches_only_its_own_key():
    # Arrange
    user = User.objects.create_user(username="verify-owner", password=None)
    key, raw = APIKey.create_key(user=user, name="verify")
    # Act
    verdicts = (key.verify_key(raw), key.verify_key(raw + "x"))
    # Assert
    assert verdicts == (True, False)
