"""Our own model for named users; everybody else keeps asking with their own key."""

import json

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.integrations_app.models import IntegrationConnection
from apps.infra.llm_app.assistant import destinations
from apps.infra.llm_app.models import LLMConnection

MODEL = "own-model-test"


@pytest.fixture(autouse=True)
def one_named_user(settings, monkeypatch):
    for name in ("PROVIDER", "MODEL", "API_BASE", "API_KEY"):
        monkeypatch.delenv(f"SCITEX_APP_LLM_{name}", raising=False)
    settings.SCITEX_HUB_MANAGED_ASSISTANT_ENABLED = True
    settings.SCITEX_HUB_ASSISTANT_OWN_KEYS_ELSE = True
    settings.SCITEX_HUB_AI_CHAT_ENDPOINTS = {"openai": "https://api.example.com/v1"}
    settings.SCITEX_HUB_ASSISTANT_DESTINATIONS = json.dumps(
        [
            {
                "provider": "Ours",
                "model": MODEL,
                "api_base": "http://127.0.0.1:1/v1",
                "self_hosted": True,
                "staff_only": True,
                "users": ["named-user"],
            }
        ]
    )


def _user(name, own_key=False):
    user = User.objects.create_user(name)
    if own_key:
        connection = IntegrationConnection.objects.create(
            user=user, service="openai", status="active"
        )
        LLMConnection.objects.update_or_create(
            connection=connection,
            defaults={"default_model": "their-model"},
        )
    return user


def _shown(user):
    client = Client()
    client.force_login(user)
    return client.get(reverse("llm_app:api_current_model")).json()


def _ask(user, view, **headers):
    client = Client()
    if not headers:
        client.force_login(user)
    named = destinations.catalog(User(username="named-user"))[0].id
    body = json.dumps({"prompt": "hello", "destination_id": named})
    return client.post(
        reverse(f"llm_app:{view}"), body, content_type="application/json", **headers
    )


@pytest.mark.django_db
def test_the_named_user_is_shown_our_model():
    # Arrange
    user = _user("named-user")
    # Act
    shown = _shown(user)
    # Assert
    assert [row["model"] for row in shown["destinations"]] == [MODEL]


@pytest.mark.django_db
def test_somebody_with_an_own_key_keeps_it():
    # Arrange
    user = _user("key-user", own_key=True)
    # Act
    shown = _shown(user)
    # Assert
    assert (shown["model"], "destinations" in shown) == ("their-model", False)


@pytest.mark.django_db
def test_somebody_without_a_key_is_told_where_to_set_one():
    # Arrange
    user = _user("plain-user")
    # Act
    shown = _shown(user)
    # Assert
    assert shown["settings_url"] == "/accounts/settings/ai-providers/"


@pytest.mark.django_db
def test_our_model_is_not_mentioned_to_anybody_else():
    # Arrange
    user = _user("plain-user")
    # Act
    shown = json.dumps(_shown(user))
    # Assert
    assert MODEL not in shown


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("view", ["api_chat", "api_chat_stream"])
@pytest.mark.parametrize("own_key", [False, True])
def test_naming_our_model_directly_is_refused(view, own_key):
    # Arrange
    user = _user("other-user", own_key=own_key)
    # Act
    response = _ask(user, view)
    # Assert
    assert response.status_code == (409 if own_key else 503)


@pytest.mark.django_db(transaction=True)
def test_an_api_key_opens_no_way_to_it():
    # Arrange
    _row, key = APIKey.create_key(_user("other-user"), "test")
    # Act
    response = _ask(None, "api_chat", HTTP_AUTHORIZATION=f"Bearer {key}")
    # Assert
    assert response.status_code in (302, 401, 403)


@pytest.mark.parametrize("own_keys_else", [False, True])
def test_without_the_managed_assistant_nobody_has_it(settings, own_keys_else):
    # Arrange
    settings.SCITEX_HUB_MANAGED_ASSISTANT_ENABLED = False
    settings.SCITEX_HUB_ASSISTANT_OWN_KEYS_ELSE = own_keys_else
    # Act
    managed = destinations.managed_for(User(username="named-user"))
    # Assert
    assert managed is False


def test_a_managed_deployment_refuses_others_as_before(settings):
    # Arrange
    settings.SCITEX_HUB_ASSISTANT_OWN_KEYS_ELSE = False
    # Act
    managed = destinations.managed_for(User(username="other-user"))
    # Assert
    assert managed is True
