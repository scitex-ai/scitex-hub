"""An owner can revoke anonymous access without losing the conversation."""

import pytest
from django.test import Client
from django.urls import reverse

from apps.infra.llm_app.models import ChatMessage, ChatSession


@pytest.mark.django_db
def test_unshare_revokes_existing_page_and_api_links(client, django_user_model):
    user = django_user_model.objects.create_user(username="chat-owner")
    session = ChatSession.objects.create(user=user, title="Example", is_shared=True)
    message = ChatMessage.objects.create(
        session=session, role="user", text="Example transcript marker"
    )
    links = [
        reverse(f"llm_app:{name}", args=[session.share_token])
        for name in ("shared_session", "api_shared_session")
    ]
    reader = Client()
    for url in links:
        response = reader.get(url)
        assert response.status_code == 200
        assert message.text.encode() in response.content
        assert "no-store" in response["Cache-Control"]
        assert "private" in response["Cache-Control"]

    client.force_login(user)
    result = client.patch(
        reverse("llm_app:api_session_detail", args=[session.pk]),
        {"is_shared": False},
        content_type="application/json",
    )
    assert result.status_code == 200
    assert result.json()["is_shared"] is False

    for url in links:
        response = reader.get(url)
        assert response.status_code == 404
        assert message.text.encode() not in response.content
    private = client.get(reverse("llm_app:api_session_messages", args=[session.pk]))
    assert private.status_code == 200
    assert private.json()["messages"][0]["text"] == message.text
