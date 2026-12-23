"""An authenticator app on the same phone can be registered.

The operator could not register his (2026-12-23): the phone cannot scan its own
screen, and coming back from the app loads the page again, which made a new key.
"""

import re
import time
from html import unescape

import pytest
from allauth.mfa.totp.internal.auth import SECRET_SESSION_KEY, hotp_value
from django.contrib.auth.models import User
from django.urls import reverse

from apps.infra.auth_app.mfa_policy import has_totp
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
    assert (
        f'id="setup-key">{page.context["form"].secret}</code>' in page.content.decode()
    )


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


def _sign_in(client):
    """Sign in and give the password once more, as the registration asks."""
    form = {"username": "phone", "password": PASSWORD}
    client.post(reverse("auth_app:login"), form)
    client.post(reverse("account_reauthenticate"), {"password": PASSWORD})


def _register(client, seconds_ago):
    """Open the page, take the code the app showed then, and send it."""
    key = client.get(reverse("mfa_activate_totp")).context["form"].secret
    counter = int((time.time() - seconds_ago) // 30)
    code = f"{hotp_value(key, counter):06d}"
    return client.post(reverse("mfa_activate_totp"), {"code": code})


def _made_older(client, seconds):
    session = client.session
    for record in session["account_authentication_methods"]:
        record["at"] -= seconds
    session.save()


def test_the_code_that_has_just_changed_still_registers(client, db):
    # Arrange
    user = User.objects.create_user("phone", "phone@example.org", PASSWORD)
    _sign_in(client)
    # Act
    _register(client, seconds_ago=30)
    # Assert
    assert has_totp(user)


def test_an_old_code_does_not_register(client, db):
    # Arrange
    user = User.objects.create_user("phone", "phone@example.org", PASSWORD)
    _sign_in(client)
    # Act
    _register(client, seconds_ago=120)
    # Assert
    assert not has_totp(user)


def test_ten_minutes_in_the_other_app_are_not_too_long(client, db):
    # Arrange
    user = User.objects.create_user("phone", "phone@example.org", PASSWORD)
    _sign_in(client)
    client.get(reverse("mfa_activate_totp"))
    _made_older(client, 600)
    # Act
    _register(client, seconds_ago=0)
    # Assert
    assert has_totp(user)


def test_an_hour_later_the_password_is_asked_again(client, db):
    # Arrange
    User.objects.create_user("phone", "phone@example.org", PASSWORD)
    _sign_in(client)
    _made_older(client, 3600)
    # Act
    page = client.get(reverse("mfa_activate_totp"))
    # Assert
    assert page.url.startswith(reverse("account_reauthenticate"))


def test_signing_out_waits_in_the_menu(setup_page):
    # Arrange
    # Act
    page = setup_page().content.decode()
    menu = page.split('<details class="menu">')[1].split("</details>")[0]
    # Assert
    assert (
        reverse("auth_app:logout") in menu,
        page.count(reverse("auth_app:logout")),
    ) == (
        True,
        1,
    )
