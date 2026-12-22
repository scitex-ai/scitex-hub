"""An account limited to its approved AI reaches no other, by any route.

Trial accounts of outside people: a model added later, the person's own key,
the SciTeX-funded messages and the app builder's chat are all closed to them.
Real accounts and rows, the Hub's endpoints, a real provider server.
"""

import json

import pytest
from django.apps import apps
from django.contrib import admin
from django.contrib.auth.models import Permission, User
from django.test import RequestFactory, override_settings
from django.urls import reverse

from apps.infra.integrations_app.models import IntegrationConnection
from apps.infra.llm_app.models import LLMConnection
from apps.infra.llm_app.services import UserLLMService
from tests.apps.llm_app.restricted_destination import (
    HeldProvider,
    approve,
    destination,
    listed,
    post,
    signed_in,
    without_table,
)
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import _stream

pytestmark = pytest.mark.django_db(transaction=True)


def _limit(user, on=True):
    rules = apps.get_model("llm_app", "AssistantAccountRule").objects
    return rules.create(user=user, only_approved_destinations=on)


@pytest.fixture
def outsider():
    user = User.objects.create_user("trial-account")
    _limit(user)
    return user


@pytest.fixture
def provider():
    with HeldProvider("an answer") as server:
        yield server


@pytest.fixture
def ordinary(provider):
    """An ordinary destination: its entry asks for no approval."""
    with destination(provider.base, tools=False) as chosen:
        yield chosen


@pytest.fixture
def own_key():
    """Gives an account its own, active provider key."""

    def give(user):
        connection = IntegrationConnection.objects.create(
            user=user, service="anthropic", status="active"
        )
        connection.set_api_key("a-key-of-ones-own")
        connection.save()
        LLMConnection.objects.create(connection=connection, default_model="m")

    return give


# --- the managed list -----------------------------------------------------------------


@pytest.mark.parametrize("stream", [True, False])
def test_a_newly_added_destination_is_refused(outsider, ordinary, provider, stream):
    # Arrange
    client = signed_in(outsider)
    # Act
    answer = post(client, ordinary, stream=stream)
    # Assert
    assert (answer.status_code, answer.json()["category"], provider.requests) == (
        403,
        "approval_required",
        [],
    )


def test_an_approved_destination_works(outsider, ordinary):
    # Arrange
    approve(outsider, ordinary)
    # Act
    events = _stream(post(signed_in(outsider), ordinary))
    # Assert
    assert [e["text"] for e in events if e["type"] == "chunk"] == ["an answer"]


def test_only_the_approved_destination_is_listed(
    outsider, ordinary, default_destination, provider
):
    # Arrange
    default_destination(provider.base)
    approve(outsider, ordinary)
    # Act
    labels = listed(signed_in(outsider))
    # Assert
    assert labels == ["Restricted"]


def test_a_direct_request_to_another_model_is_refused(
    outsider, ordinary, default_destination, provider
):
    # Arrange: approved for one, asking the default by its id.
    from apps.infra.llm_app.assistant.destinations import configured_default

    default_destination(provider.base)
    approve(outsider, ordinary)
    # Act
    answer = post(signed_in(outsider), configured_default().id)
    # Assert
    assert (answer.status_code, provider.requests) == (403, [])


def test_a_revoked_approval_leaves_no_ai(outsider, ordinary, default_destination):
    # Arrange
    default_destination("http://127.0.0.1:9/v1")
    approval = approve(outsider, ordinary)
    # Act
    approval.revoke(approval.reviewed_by)
    # Assert
    answer = signed_in(outsider).get(reverse("llm_app:api_current_model")).json()
    assert (answer["success"], answer["category"]) == (False, "approval_required")


def test_the_person_is_told_in_japanese(outsider, ordinary, compiled_catalogs):
    # Arrange
    client = signed_in(outsider)
    client.cookies["django_language"] = "ja"
    # Act
    answer = client.get(reverse("llm_app:api_current_model")).json()
    # Assert
    assert answer["message"] == (
        "お使いのアカウントでは、管理者が承認したAIだけを利用できますが、有効な承認が"
        "ありません。管理者にお問い合わせください。"
    )


# --- the other routes ------------------------------------------------------------------


@pytest.mark.parametrize("name", ["api_chat_stream", "api_chat"])
@override_settings(SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=False)
def test_the_chat_without_a_managed_list_is_refused(outsider, own_key, name):
    # Arrange
    own_key(outsider)
    # Act
    answer = signed_in(outsider).post(
        reverse(f"llm_app:{name}"),
        {"prompt": "hi", "destination_id": "x"},
        content_type="application/json",
    )
    # Assert
    assert (answer.status_code, answer.json()["category"]) == (403, "approval_required")


def test_the_accounts_own_key_is_not_used(outsider, own_key):
    # Arrange
    own_key(outsider)
    # Act
    service = UserLLMService(outsider)
    # Assert
    assert service.connection is None


@pytest.fixture
def funded(outsider):
    """The funded messages, for an outsider whose email is proven."""
    from apps.infra.auth_app.models import EmailVerification
    from apps.infra.llm_app.funded_chat.config import FundedChatConfig
    from apps.infra.llm_app.funded_chat.service import FundedChatService

    User.objects.filter(pk=outsider.pk).update(email="trial@example.org")
    outsider.refresh_from_db()
    EmailVerification.objects.create(
        user=outsider, email="trial@example.org", is_verified=True
    )
    config = FundedChatConfig(enabled=True, provider="p", model="m", api_key="")
    return FundedChatService(config=config)


def test_no_funded_message_is_offered(outsider, funded):
    # Arrange
    offered = funded.snapshot
    # Act
    snapshot = offered(outsider)
    # Assert
    assert (snapshot.category, snapshot.remaining) == ("approval_required", None)


def test_a_funded_message_is_refused(outsider, funded):
    # Arrange
    from apps.infra.llm_app.funded_chat.service import FundedChatDenied

    # Act
    category = None
    try:
        funded.reserve(outsider, idempotency_key="k", request_body=b"{}")
    except FundedChatDenied as denied:
        category = denied.category
    # Assert
    assert category == "approval_required"


def test_the_app_builders_chat_is_refused(outsider, own_key):
    # Arrange
    from apps.workspace.apps_app.services.appmaker_agent import resolve_chat_backend

    own_key(outsider)
    # Act
    backend = resolve_chat_backend(outsider)
    # Assert
    assert backend is None


def test_the_writers_ai_task_is_refused(outsider):
    # Arrange
    from apps.workspace.writer_app.tasks import ai_suggest

    # Act
    result = ai_suggest.apply(args=[outsider.pk, "text", "abstract"]).get()
    # Assert
    assert result["success"] is False


def test_a_terminal_gets_no_key_injected(outsider, own_key):
    # Arrange
    from apps.workspace.console_app.services import terminal_provider

    own_key(outsider)
    # Act
    compose = terminal_provider.resolve_provider_env
    # Assert
    with pytest.raises(terminal_provider.ProviderNotAllowedError):
        compose("anthropic-api-key", outsider.username)


# --- failing closed; everybody else --------------------------------------------------------


def test_an_unreadable_rule_refuses_the_turn(ordinary, provider):
    # Arrange
    client = signed_in(User.objects.create_user("unlucky-account"))
    # Act
    with without_table("AssistantAccountRule"):
        answer = post(client, ordinary)
    # Assert
    assert (answer.status_code, provider.requests) == (403, [])


def test_an_ordinary_account_is_not_affected(ordinary):
    # Arrange
    user = User.objects.create_user("ordinary-account")
    # Act
    events = _stream(post(signed_in(user), ordinary))
    # Assert
    assert [e["text"] for e in events if e["type"] == "chunk"] == ["an answer"]


def test_a_rule_that_is_switched_off_does_not_limit(ordinary):
    # Arrange
    user = User.objects.create_user("no-longer-limited")
    _limit(user, on=False)
    # Act
    answer = post(signed_in(user), ordinary)
    # Assert
    assert answer.status_code == 200


def test_an_ordinary_accounts_own_key_still_works(own_key):
    # Arrange
    user = User.objects.create_user("key-owner")
    own_key(user)
    # Act
    service = UserLLMService(user)
    # Assert
    assert service.connection is not None


@pytest.mark.parametrize(
    "codename, allowed",
    [
        ("approve_assistantdestinationapproval", True),
        ("change_assistantdestinationapproval", False),
    ],
)
def test_the_rule_is_edited_by_whoever_may_approve(codename, allowed):
    # Arrange
    staff = User.objects.create_user("rule-editor", is_staff=True)
    staff.user_permissions.set(Permission.objects.filter(codename=codename))
    request = RequestFactory().get("/admin/")
    request.user = User.objects.get(pk=staff.pk)
    page = admin.site._registry[apps.get_model("llm_app", "AssistantAccountRule")]
    # Act
    may = (page.has_add_permission(request), page.has_change_permission(request))
    # Assert
    assert may == (allowed, allowed)


def test_the_pane_message_is_json_the_pane_can_show(outsider, ordinary):
    # Arrange
    client = signed_in(outsider)
    # Act
    answer = client.get(reverse("llm_app:api_current_model"))
    # Assert
    assert json.loads(answer.content)["message"].startswith("Your account can only")


# EOF
