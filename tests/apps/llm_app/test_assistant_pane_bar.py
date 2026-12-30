"""The assistant pane's switch, input and limits, as the server gives them.

The switch "Can act" / "Conversation only" sets the account's own setting
(``UserProfile.assistant_chat_only``) through the Hub API; the pane beside an
app has the small input; the pane reads its limits from the server's own.

Real users, the Hub's URLconf through Django's test client, the real templates.
"""

import json
import re
import uuid

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.infra.accounts_app.models import UserProfile
from apps.infra.llm_app import chat_limits
from apps.infra.llm_app.assistant.chat_only import chat_only, set_chat_only

SETTINGS = "/api/v1/hub/assistant-settings/me"
BESIDE_AN_APP = {"embed": "1", "ctx_path": "/apps/writer/"}


@pytest.fixture
def user(db):
    return User.objects.create_user("pane-owner")


@pytest.fixture
def client(user):
    browser = Client()
    browser.force_login(user)
    return browser


def _patch(client, body, address=SETTINGS):
    return client.generic(
        "PATCH",
        address,
        json.dumps(body),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
    )


def _switch(client, **query):
    """The switch of the chat page: its attributes and its text."""
    page = client.get("/chat/", query).content.decode()
    tag, text = re.search(
        r"(<button[^>]*data-ai-chat-only[^>]*>)([^<]*)<", page
    ).groups()
    return tag, text


@pytest.mark.parametrize("on", [True, False])
def test_the_switch_stores_the_accounts_setting(client, user, on):
    # Arrange
    set_chat_only(user, not on)
    # Act
    response = _patch(client, {"chat_only": on})
    # Assert
    assert (response.status_code, response.json()["data"], chat_only(user)) == (
        200,
        {"id": "me", "chat_only": on},
        on,
    )


def test_the_setting_is_read_for_every_device(client, user):
    # Arrange
    set_chat_only(user, True)
    # Act
    response = client.get(SETTINGS)
    # Assert
    assert response.json()["data"] == {"id": "me", "chat_only": True}


@pytest.mark.parametrize("body", [{}, {"chat_only": "maybe"}, {"chat_only": None}])
def test_an_unclear_choice_stores_nothing(client, user, body):
    # Arrange
    set_chat_only(user, True)
    # Act
    response = _patch(client, body)
    # Assert
    assert (response.status_code, chat_only(user)) == (400, True)


def test_the_setting_of_another_account_is_not_found(client, user):
    # Arrange
    other = User.objects.create_user("pane-other")
    # Act
    response = _patch(
        client, {"chat_only": True}, SETTINGS.replace("me", str(other.pk))
    )
    # Assert
    assert (
        response.status_code,
        UserProfile.objects.filter(assistant_chat_only=True).count(),
    ) == (404, 0)


def test_a_visitor_without_a_login_is_refused(db):
    # Arrange
    visitor = Client()
    # Act
    response = _patch(visitor, {"chat_only": True})
    # Assert
    assert response.status_code == 401


def test_an_oauth_client_cannot_lift_the_limit(user):
    # Arrange
    from apps.infra.accounts_app.services.api_oauth import delegated_grants

    # Act
    grants = delegated_grants("*:read", user)
    # Assert
    assert "hub:assistant-settings:read" not in grants


@pytest.mark.parametrize(
    "query", [BESIDE_AN_APP, {}], ids=["beside an app", "full chat"]
)
@pytest.mark.parametrize(
    ("on", "pressed", "text"),
    [(True, "true", "Conversation only"), (False, "false", "Can act")],
)
def test_the_page_opens_with_the_stored_setting(client, user, query, on, pressed, text):
    # Arrange
    set_chat_only(user, on)
    # Act
    tag, shown = _switch(client, **query)
    # Assert
    assert (f'aria-pressed="{pressed}"' in tag, shown) == (True, text)


def test_the_switch_reads_in_japanese(client, user, compiled_catalogs):
    # Arrange
    client.cookies["django_language"] = "ja"
    # Act
    tag, shown = _switch(client, **BESIDE_AN_APP)
    # Assert
    assert (shown, 'data-label-on="会話のみ"' in tag) == ("操作可", True)


@pytest.mark.parametrize(
    ("query", "rows", "keys_named"),
    [(BESIDE_AN_APP, "2", False), ({}, "4", True)],
    ids=["beside an app", "full chat"],
)
def test_the_input_beside_an_app_is_small(client, query, rows, keys_named):
    # Arrange
    page = client.get("/chat/", query).content.decode()
    # Act
    box = re.search(r'<textarea id="stx-shell-ai-input".*?>', page, re.S).group(0)
    # Assert
    assert (f'rows="{rows}"' in box, "Alt+A" in box) == (True, keys_named)


def test_the_pane_states_the_servers_own_limits(client):
    # Arrange
    page = client.get("/chat/", BESIDE_AN_APP).content.decode()
    # Act
    stated = [
        int(re.search(rf'data-{name}="(\d+)"', page).group(1))
        for name in ("request-bytes", "images", "image-mb")
    ]
    # Assert
    assert stated == [
        chat_limits.MAX_CHAT_HTTP_BODY_BYTES,
        chat_limits.MAX_CHAT_IMAGES,
        chat_limits.MAX_CHAT_IMAGE_FILE_MB,
    ]
