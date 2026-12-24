"""Before a free message is sent, the pane says to whom it goes."""

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse
from django.utils import translation

from apps.infra.llm_app.views.chat_destination import free_messages_note


@pytest.fixture
def free_messages(settings):
    settings.SCITEX_HUB_MANAGED_ASSISTANT_ENABLED = False
    settings.SCITEX_HUB_AI_CHAT_ENDPOINTS = {"groq": "https://api.groq.com/openai/v1"}
    settings.SCITEX_FUNDED_CHAT_ENABLED = True
    settings.SCITEX_FUNDED_CHAT_PROVIDER = "groq"
    settings.SCITEX_FUNDED_CHAT_MODEL = "groq/openai/gpt-oss-120b"
    settings.SCITEX_FUNDED_CHAT_API_KEY = "test"
    settings.SCITEX_FUNDED_CHAT_GLOBAL_DAILY_CAP_USD = "1"
    settings.SCITEX_FUNDED_CHAT_PROVIDER_DAILY_CAP_USD = "1"
    settings.SCITEX_FUNDED_CHAT_MAX_REQUEST_COST_USD = "0.02"


@pytest.mark.django_db
def test_the_pane_gets_the_sentence_with_the_destination(free_messages):
    # Arrange
    client = Client()
    client.force_login(User.objects.create_user("free-note"))
    # Act
    shown = client.get(reverse("llm_app:api_current_model")).json()
    # Assert
    assert "Groq (USA)" in shown["note"]


def test_the_sentence_is_japanese_on_a_japanese_page():
    # Arrange
    language = "ja"
    # Act
    with translation.override(language):
        note = free_messages_note("groq")
    # Assert
    assert note == (
        "無料メッセージ：質問とこの会話は Groq（米国）に送られます。"
        "添付した画像も送られます。ほかのファイルの中身は送られません。"
    )


def test_a_provider_without_a_known_country_is_named_at_least():
    # Arrange
    provider = "somebody"
    # Act
    note = free_messages_note(provider)
    # Assert
    assert note == "Free messages: your question and this conversation are sent to somebody."


@pytest.mark.django_db
def test_the_choice_names_the_model_and_not_its_routing_path(free_messages):
    # Arrange
    client = Client()
    client.force_login(User.objects.create_user("free-label"))
    # Act
    shown = client.get(reverse("llm_app:api_current_model")).json()
    # Assert
    assert shown["destination"]["label"] == "Free · gpt-oss-120b (Groq)"
