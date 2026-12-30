import json

import pytest

from apps.infra.llm_app.models import ChatMessage, ChatSession
from apps.infra.llm_app.views.sessions import (
    api_session_add_message,
    api_session_messages,
    api_shared_session,
)


@pytest.mark.django_db
def test_history_scope_round_trips_privately(rf, django_user_model):
    user = django_user_model.objects.create_user(username="history-scope")
    session = ChatSession.objects.create(
        user=user, title="Synthetic survey", is_shared=True
    )
    legacy = ChatMessage.objects.create(session=session, role="user", text="Old turn")
    scope = json.dumps(["destination-a", "demo/seri"])
    request = rf.post(
        "/",
        data={"role": "assistant", "text": "Reviewed answer", "history_scope": scope},
        content_type="application/json",
    )
    request.user = user

    response = api_session_add_message(request, session.pk)
    assert response.status_code == 200
    saved_id = json.loads(response.content)["id"]

    request = rf.get("/")
    request.user = user
    private = json.loads(api_session_messages(request, session.pk).content)
    assert {m["id"]: m["history_scope"] for m in private["messages"]} == {
        legacy.id: "",
        saved_id: scope,
    }
    shared = json.loads(api_shared_session(rf.get("/"), session.share_token).content)
    assert all("history_scope" not in message for message in shared["messages"])


@pytest.mark.django_db
def test_a_model_switch_note_is_saved_with_the_conversation(rf, django_user_model):
    # Arrange
    user = django_user_model.objects.create_user(username="note-saver")
    session = ChatSession.objects.create(user=user, title="Pane")
    note = "AI モデルを Qwen4 · TSUBAME に切り替えました（会話は続いています）"
    request = rf.post(
        "/", data={"role": "note", "text": note}, content_type="application/json"
    )
    request.user = user

    # Act
    response = api_session_add_message(request, session.pk)
    listing = rf.get("/")
    listing.user = user
    messages = json.loads(api_session_messages(listing, session.pk).content)["messages"]

    # Assert
    assert (response.status_code, [(m["role"], m["text"]) for m in messages]) == (
        200,
        [("note", note)],
    )
