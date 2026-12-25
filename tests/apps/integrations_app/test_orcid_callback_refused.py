#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/apps/integrations_app/test_orcid_callback_refused.py
"""ORCID sends the user back without a code when they press "Deny".

The view looked at an undefined name there and answered with a server error
instead of the notice.
"""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db


@pytest.fixture
def client_waiting_for_orcid():
    user = get_user_model().objects.create_user(username="alice", password="pw-x")
    client = Client()
    client.force_login(user)
    session = client.session
    session["orcid_oauth_state"] = "s1"
    session.save()
    return client


def test_refused_orcid_authorization_shows_a_notice(client_waiting_for_orcid):
    # Arrange
    url = reverse("integrations_app:orcid_callback")
    # Act
    response = client_waiting_for_orcid.get(
        url, {"state": "s1", "error": "access_denied"}
    )
    # Assert
    notices = [str(message) for message in get_messages(response.wsgi_request)]
    assert notices == ["ORCID authorization failed: access_denied"]


# EOF
