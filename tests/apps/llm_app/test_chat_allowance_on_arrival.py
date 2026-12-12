#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The allowance line is right or absent when the chat opens; it never waits.

Card: hub-dock-agent-panel-usability-20261206. "Checking your free-message
allowance…" stayed on screen for good: no view put ``chat_allowance`` in the
template context and no script asked for it afterwards, so the partial's
unknown state was permanent. The allowance is now read while the chat page
renders, and an unknown allowance shows nothing.
"""

from __future__ import annotations

import re

import pytest
from django.contrib.auth.models import AnonymousUser, User
from django.template.loader import render_to_string
from django.test import RequestFactory, override_settings

from apps.infra.llm_app.chat_allowance import allowance_for_request

ALLOWANCE = "chat/partials/chat_allowance.html"
FUNDED = dict(
    SCITEX_FUNDED_CHAT_ENABLED=True,
    SCITEX_FUNDED_CHAT_PROVIDER="deepseek",
    SCITEX_FUNDED_CHAT_MODEL="deepseek-chat",
    SCITEX_FUNDED_CHAT_API_KEY="placeholder-not-a-key",
    SCITEX_FUNDED_CHAT_GLOBAL_DAILY_CAP_USD="5.00",
    SCITEX_FUNDED_CHAT_PROVIDER_DAILY_CAP_USD="3.00",
    SCITEX_FUNDED_CHAT_MAX_REQUEST_COST_USD="0.05",
    SCITEX_FUNDED_CHAT_REQUESTS_PER_MINUTE=100,
)


def _chat_request(user, initial_pane="chat"):
    request = RequestFactory().get("/chat/", {"embed": "1"})
    request.user = user
    if initial_pane:
        request.initial_pane = initial_pane
    return request


def _verified_user(username="arrival"):
    from apps.infra.auth_app.models import EmailVerification

    user = User.objects.create_user(
        username=username, email=f"{username}@example.com", password="unused"
    )
    EmailVerification.objects.create(user=user, email=user.email, is_verified=True)
    return user


def test_an_unknown_allowance_is_not_shown_and_says_nothing():
    # Arrange
    context = {}
    # Act
    html = render_to_string(ALLOWANCE, context)
    tag = re.search(r"<div[^>]*data-chat-allowance[^>]*>", html, re.DOTALL).group(0)
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()
    # Assert
    assert (" hidden" in tag, text) == (True, "")


def test_a_known_allowance_is_shown():
    # Arrange
    context = {
        "allowance": {
            "state": "available",
            "model": "deepseek-chat",
            "remaining": 7,
            "total": 10,
        }
    }
    # Act
    html = render_to_string(ALLOWANCE, context)
    tag = re.search(r"<div[^>]*data-chat-allowance[^>]*>", html, re.DOTALL).group(0)
    # Assert
    assert " hidden" not in tag


def test_a_signed_out_visitor_gets_no_allowance():
    # Arrange
    request = _chat_request(AnonymousUser())
    # Act
    allowance = allowance_for_request(request)
    # Assert
    assert allowance["state"] == "unknown"


@pytest.mark.django_db
@override_settings(**FUNDED)
def test_the_chat_page_reports_the_real_remaining_count_on_arrival():
    # Arrange
    request = _chat_request(_verified_user())
    # Act
    allowance = allowance_for_request(request)
    # Assert
    assert (allowance["state"], allowance["remaining"], allowance["total"]) == (
        "available",
        10,
        10,
    )


@pytest.mark.django_db
@override_settings(**FUNDED, SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True)
def test_managed_assistant_hides_the_funded_allowance():
    # Arrange
    request = _chat_request(_verified_user("managed"))
    # Act
    allowance = allowance_for_request(request)
    # Assert
    assert (allowance["state"], allowance["remaining"]) == ("unknown", None)


@pytest.mark.django_db
@override_settings(**FUNDED)
def test_pages_that_only_carry_the_hidden_pane_do_not_read_the_ledger(
    django_assert_num_queries,
):
    # Arrange
    request = _chat_request(_verified_user("elsewhere"), initial_pane="editor")
    # Act
    with django_assert_num_queries(0):
        allowance = allowance_for_request(request)
    # Assert
    assert allowance["state"] == "unknown"


@pytest.mark.django_db
@override_settings(**FUNDED)
def test_a_user_on_their_own_provider_key_sees_no_free_allowance():
    # Arrange
    from apps.infra.integrations_app.models import IntegrationConnection

    user = _verified_user("ownkey")
    IntegrationConnection.objects.create(
        user=user, service="anthropic", status="active"
    )
    # Act
    allowance = allowance_for_request(_chat_request(user))
    # Assert
    assert allowance["state"] == "unknown"


@pytest.mark.django_db
@override_settings(SCITEX_FUNDED_CHAT_ENABLED=False)
def test_a_switched_off_allowance_shows_nothing_rather_than_a_guess():
    # Arrange
    request = _chat_request(_verified_user("off"))
    # Act
    allowance = allowance_for_request(request)
    # Assert
    assert (allowance["state"], allowance["remaining"]) == ("unknown", None)


def test_the_chat_pane_reads_the_allowance_while_it_renders():
    # Arrange
    from pathlib import Path

    repo = Path(__file__).resolve().parents[3]
    pane = repo / "templates/global_base_partials/workspace_chat_pane.html"
    # Act
    source = pane.read_text()
    # Assert
    assert "{% chat_allowance as chat_allowance %}" in source


# EOF
