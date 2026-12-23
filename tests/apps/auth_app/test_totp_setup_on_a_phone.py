"""An authenticator app on the same phone can be registered.

The operator could not register his (2026-12-23): the phone cannot scan its own
screen, and coming back from the app loads the page again, which made a new key.
"""

import re
import time
from html import unescape

import pytest
from allauth.mfa.totp.internal.auth import SECRET_SESSION_KEY
from django.contrib.auth.models import User
from django.urls import reverse

from apps.infra.auth_app.totp_setup import KEEP_SECONDS, MADE_AT

PASSWORD = "pw-1234567890"  # pragma: allowlist secret


@pytest.fixture
def setup_page(client, db):
    """Open the registration page as a person who has just given the password."""
    User.objects.create_user("phone", "phone@example.org", PASSWORD)
    client.login(username="phone", password=PASSWORD)
    client.post(reverse("account_reauthenticate"), {"password": PASSWORD})
    return lambda: client.get(reverse("mfa_activate_totp"))


def test_the_key_can_be_copied_from_the_page(setup_page):
    # Arrange
    # Act
    page = setup_page()
    # Assert
    assert f'id="setup-key">{page.context["form"].secret}</code>' in page.content.decode()


def test_one_tap_opens_the_app_on_the_same_phone(setup_page):
    # Arrange
    # Act
    page = setup_page()
    link = unescape(re.search(r'class="open" href="([^"]+)"', page.content.decode())[1])
    # Assert
    assert link.startswith("otpauth://totp/") and (
        f"secret={page.context['form'].secret}" in link
    )


def test_the_key_stays_when_the_page_loads_again(setup_page):
    # Arrange
    first = setup_page().context["form"].secret
    # Act
    second = setup_page().context["form"].secret
    # Assert
    assert second == first


def test_a_key_shown_long_ago_is_replaced(setup_page, client):
    # Arrange
    first = setup_page().context["form"].secret
    session = client.session
    session[MADE_AT] = int(time.time()) - KEEP_SECONDS - 1
    session.save()
    # Act
    second = setup_page().context["form"].secret
    # Assert
    assert (second != first, client.session[SECRET_SESSION_KEY]) == (True, second)


def _sign_in(client, password=PASSWORD):
    form = {"username": "phone", "password": password}
    return client.post(reverse("auth_app:login"), form)


def test_the_page_opens_right_after_signing_in(client, db):
    # Arrange
    User.objects.create_user("phone", "phone@example.org", PASSWORD)
    _sign_in(client)
    # Act
    page = client.get(reverse("mfa_activate_totp"))
    # Assert
    assert page.status_code == 200


def test_some_time_after_signing_in_the_password_is_asked_again(client, db):
    # Arrange
    User.objects.create_user("phone", "phone@example.org", PASSWORD)
    _sign_in(client)
    session = client.session
    for record in session["account_authentication_methods"]:
        record["at"] -= 3600
    session.save()
    # Act
    page = client.get(reverse("mfa_activate_totp"))
    # Assert
    assert page.url.startswith(reverse("account_reauthenticate"))
