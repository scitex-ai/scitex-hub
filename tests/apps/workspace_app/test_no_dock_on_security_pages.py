"""The account security pages stand alone: no dock, and with it no chat."""

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse


@pytest.fixture
def signed_in(db):
    client = Client()
    client.force_login(User.objects.create_user("no-dock-user", password="x-Long-1!"))
    return client


@pytest.mark.guards(defect="the chat stood beside a user's recovery codes")
def test_a_security_page_has_no_dock(signed_in):
    # Arrange
    url = reverse("account_reauthenticate")
    # Act
    response = signed_in.get(url)
    # Assert
    assert (response.status_code, b"data-site-dock" in response.content) == (200, False)


def test_a_page_of_the_hub_keeps_its_dock(signed_in):
    # Arrange
    url = "/apps/"
    # Act
    response = signed_in.get(url, follow=True)
    # Assert
    assert b"data-site-dock" in response.content


@pytest.mark.guards(defect="on a phone the chat covered half of the approval page")
def test_the_page_that_approves_secrets_has_no_dock_and_no_chat(signed_in):
    # Arrange
    url = "/security/keeper/review/"
    # Act
    page = signed_in.get(url).content
    # Assert
    assert [mark in page for mark in (b"data-site-dock", b"stx-shell-ai-panel\"")] == [
        False,
        False,
    ]
