"""The other language is one press away in the header of every page."""

import re

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

_BUTTON = re.compile(r"<form [^>]*data-header-language>.*?</form>", re.S)


def _header_button(client, url):
    row = client.get(url).content.decode().split('id="mobile-header-menu"')[0]
    found = _BUTTON.search(row)
    return found.group(0) if found else ""


@pytest.mark.django_db
@pytest.mark.parametrize("now, other", [("ja", "en"), ("en", "ja")])
def test_the_header_offers_the_other_language(now, other):
    # Arrange
    client = Client()
    client.cookies["django_language"] = now
    # Act
    button = _header_button(client, reverse("auth_app:signin"))
    # Assert
    assert f'name="language" value="{other}"' in button


@pytest.mark.django_db
def test_a_signed_in_reader_has_it_too():
    # Arrange
    client = Client()
    client.force_login(User.objects.create_user("reads-english"))
    # Act
    button = _header_button(client, reverse("accounts_app:api_keys"))
    # Assert
    assert reverse("set_language") in button


@pytest.mark.django_db
def test_the_mcp_settings_lead_an_outside_ai_to_the_api_keys():
    # Arrange
    client = Client()
    client.force_login(User.objects.create_user("connects-an-ai"))
    # Act
    html = client.get(reverse("accounts_app:mcp_tools")).content.decode()
    # Assert
    assert (
        f'<a href="{reverse("accounts_app:api_keys")}">API key</a>' in html,
        "tools loaded" in html,
    ) == (True, False)
