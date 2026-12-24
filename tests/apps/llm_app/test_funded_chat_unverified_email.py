#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""An unverified email is told to verify, not that today's messages ran out.

Release check 2026-12-06: a signed-in user whose address was never proven
asked the agent panel their FIRST question and read "You have used today's
free messages". The funded allowance is zero until the address is proven, and
the out-of-allowance wording was reused for that. The reader now gets one
sentence that says what is needed and one action (send a code to the address,
through the profile page's existing email form). A verified user who really
used today's messages keeps the out-of-allowance message.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from django.template.loader import render_to_string
from django.test import override_settings

FUNDED = dict(
    SCITEX_FUNDED_CHAT_ENABLED=True,
    SCITEX_FUNDED_CHAT_PROVIDER="deepseek",
    SCITEX_FUNDED_CHAT_MODEL="deepseek-chat",
    SCITEX_FUNDED_CHAT_API_KEY="test-funded-key",  # pragma: allowlist secret
    SCITEX_FUNDED_CHAT_GLOBAL_DAILY_CAP_USD="5.00",
    SCITEX_FUNDED_CHAT_PROVIDER_DAILY_CAP_USD="3.00",
    SCITEX_FUNDED_CHAT_MAX_REQUEST_COST_USD="0.05",
    SCITEX_FUNDED_CHAT_REQUESTS_PER_MINUTE=100,
)
VERIFY_URL = "/accounts/settings/profile/#verify-email"


def _service():
    from apps.infra.llm_app.funded_chat.config import load_funded_chat_config
    from apps.infra.llm_app.funded_chat.service import FundedChatService

    return FundedChatService(
        config=load_funded_chat_config(),
        now=lambda: datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc),
    )


def _user(name: str, *, verified: bool):
    from django.contrib.auth.models import User

    from apps.infra.auth_app.models import EmailVerification

    user = User.objects.create_user(
        username=name, email=f"{name}@example.com", password="unused"
    )
    if verified:
        EmailVerification.objects.create(user=user, email=user.email, is_verified=True)
    return user


def _refusal(service, user, key: str):
    """The category the reservation is refused with, or None when it is granted."""
    from apps.infra.llm_app.funded_chat.service import FundedChatDenied

    try:
        service.reserve(user, idempotency_key=key, request_body=b"x")
    except FundedChatDenied as denied:
        return denied.category
    return None


# --- the refusal itself ------------------------------------------------------


@pytest.mark.django_db
@override_settings(**FUNDED)
def test_an_unverified_users_first_message_is_refused_as_email_unverified():
    # Arrange
    user = _user("unproven", verified=False)
    # Act
    category = _refusal(_service(), user, "first")
    # Assert
    assert category == "email_unverified"


@pytest.mark.django_db
@override_settings(**FUNDED)
def test_an_unverified_users_allowance_reads_unverified_not_exhausted():
    # Arrange
    user = _user("unproven-line", verified=False)
    # Act
    payload = _service().snapshot(user).as_payload()
    # Assert
    assert (payload["category"], payload["state"]) == ("email_unverified", "unverified")


@pytest.mark.django_db
@override_settings(**FUNDED)
def test_a_verified_user_who_used_the_allowance_still_reads_quota_reached():
    # Arrange
    user = _user("spent", verified=True)
    service = _service()
    for number in range(10):
        service.reserve(user, idempotency_key=f"m{number}", request_body=b"x")
    # Act
    category = _refusal(service, user, "m10")
    # Assert
    assert category == "quota_reached"


# --- what the panel shows ----------------------------------------------------


def test_the_unverified_panel_message_says_verify_your_email():
    # Arrange
    from apps.infra.llm_app.funded_chat.service import FundedChatDenied
    from apps.infra.llm_app.views.chat import _funded_error_payload

    # Act
    payload = _funded_error_payload(FundedChatDenied("email_unverified"), model="x")
    # Assert
    assert payload["message"] == "Verify your email to use the assistant"


def test_the_unverified_panel_message_carries_one_action_to_send_a_code():
    # Arrange
    from apps.infra.llm_app.funded_chat.service import FundedChatDenied
    from apps.infra.llm_app.views.chat import _funded_error_payload

    # Act
    payload = _funded_error_payload(FundedChatDenied("email_unverified"), model="x")
    # Assert
    assert (payload["action_url"], payload["action_label"]) == (
        VERIFY_URL,
        "Send verification code",
    )


def test_a_limit_of_the_provider_is_said_plainly_and_leads_to_the_own_key():
    # Arrange
    from apps.infra.llm_app.funded_chat.service import FundedChatDenied
    from apps.infra.llm_app.views.chat import _funded_error_payload

    # Act
    payload = _funded_error_payload(
        FundedChatDenied("rate_limit", retry_after_seconds=30), model="x"
    )
    # Assert
    assert (payload["message"], payload["action_url"], payload["retry_after"]) == (
        "Many people are using the free AI right now. Please try again later.",
        "/ai-setup/",
        30,
    )


def test_the_out_of_allowance_message_leads_to_the_own_key_not_to_the_address():
    # Arrange
    from apps.infra.llm_app.funded_chat.service import FundedChatDenied
    from apps.infra.llm_app.views.chat import _funded_error_payload

    # Act
    payload = _funded_error_payload(FundedChatDenied("quota_reached"), model="x")
    # Assert
    assert (payload["message"], payload["action_url"]) == (
        "You have used today's free messages",
        "/ai-setup/",
    )


@pytest.mark.parametrize(
    "msgid",
    [
        "Verify your email to use the assistant",
        "Your draft is kept. We send a 6-digit code to your address.",
        "Send verification code",
        "Your email %(email)s is not verified yet. The assistant needs a "
        "verified address.",
    ],
)
def test_the_new_wording_has_a_japanese_translation(msgid):
    # Arrange
    from pathlib import Path

    from babel.messages.pofile import read_po

    po = Path(__file__).resolve().parents[3] / "locale/ja/LC_MESSAGES/django.po"
    # Act
    with po.open("rb") as handle:
        message = read_po(handle).get(msgid)
    # Assert
    assert message is not None and bool(message.string) and not message.fuzzy, msgid


def test_the_allowance_line_for_an_unverified_user_offers_the_verify_link():
    # Arrange
    allowance = {"state": "unverified", "model": "", "remaining": None}
    # Act
    html = render_to_string(
        "chat/partials/chat_allowance.html", {"allowance": allowance}
    )
    # Assert
    assert (
        "Verify your email to use the assistant" in html,
        'data-chat-allowance-action="verify-email"' in html,
        "free messages" in html,
    ) == (True, True, False)


# --- the action works: the profile page's email form mails a code -------------


@pytest.mark.django_db
def test_the_profile_page_offers_an_unverified_user_a_send_code_button(client):
    # Arrange
    user = _user("profile-unproven", verified=False)
    client.force_login(user)
    # Act
    html = client.get("/accounts/settings/profile/").content.decode()
    # Assert
    assert 'id="verify-email"' in html


@pytest.mark.django_db
def test_the_profile_page_has_no_send_code_button_for_a_verified_user(client):
    # Arrange
    user = _user("profile-proven", verified=True)
    client.force_login(user)
    # Act
    html = client.get("/accounts/settings/profile/").content.decode()
    # Assert
    assert 'id="verify-email"' not in html


@pytest.mark.django_db
def test_send_code_mints_a_code_for_this_user_and_opens_the_code_page(client):
    # Arrange
    from django.core import mail

    from apps.infra.auth_app.models import EmailVerification

    user = _user("sends-code", verified=False)
    client.force_login(user)
    # Act
    response = client.post(
        "/accounts/settings/profile/",
        {"action": "change_email", "new_email": user.email},
    )
    # Assert
    assert (
        response.status_code,
        response["Location"],
        EmailVerification.objects.filter(user=user, email=user.email).count(),
        len(mail.outbox),
    ) == (
        302,
        "/auth/verify-email/?type=email_change&email=sends-code%40example.com",
        1,
        1,
    )
