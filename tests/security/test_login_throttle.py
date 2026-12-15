"""Failed sign-in throttling, through real requests.

Repeated wrong passwords lock the (account, client) pair, the account, and
the client address for a window. While locked, even the right password is
refused with the ordinary generic answer. An operator can lift a lockout
with ``manage.py unlock_sign_in``.
"""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import Client

pytestmark = [pytest.mark.security, pytest.mark.django_db]

PASSWORD = "Correct-Horse-Battery-9"  # pragma: allowlist secret
WRONG = "not-the-password"  # pragma: allowlist secret
SIGNIN = "/auth/signin/"
ATTACKER_IP = "203.0.113.50"
OTHER_IP = "198.51.100.77"
LOCKED_TEXT = "Too many failed sign-in attempts"


@pytest.fixture
def member():
    return User.objects.create_user(
        username="member", email="member@example.org", password=PASSWORD
    )


def _sign_in(client, username, password, ip=ATTACKER_IP, **extra):
    return client.post(
        SIGNIN, {"username": username, "password": password}, REMOTE_ADDR=ip, **extra
    )


def _signed_in_as(client, user) -> bool:
    return client.session.get("_auth_user_id") == str(user.pk)


def _fail(client, username, times, ip=ATTACKER_IP):
    for _ in range(times):
        _sign_in(client, username, WRONG, ip=ip)


# -- throttling ------------------------------------------------------------------


def test_right_password_is_refused_after_five_failures(member):
    # Arrange
    client = Client()
    _fail(client, member.username, 5)
    # Act
    _sign_in(client, member.username, PASSWORD)
    # Assert
    assert not _signed_in_as(client, member)


def test_locked_attempt_shows_the_lockout_message(member):
    # Arrange
    client = Client()
    _fail(client, member.username, 5)
    # Act
    response = _sign_in(client, member.username, PASSWORD)
    # Assert
    assert LOCKED_TEXT in response.content.decode()


def test_unknown_account_gets_the_same_lockout_message():
    # Arrange
    client = Client()
    _fail(client, "nobody-here", 5)
    # Act
    response = _sign_in(client, "nobody-here", PASSWORD)
    # Assert
    assert LOCKED_TEXT in response.content.decode()


def test_pair_lock_does_not_block_the_owner_elsewhere(member):
    # Arrange
    _fail(Client(), member.username, 5)
    owner = Client()
    # Act
    _sign_in(owner, member.username, PASSWORD, ip=OTHER_IP)
    # Assert
    assert _signed_in_as(owner, member)


def test_success_resets_the_pair_counter(member):
    # Arrange
    client = Client()
    _fail(client, member.username, 4)
    _sign_in(Client(), member.username, PASSWORD)
    _fail(client, member.username, 4)
    owner = Client()
    # Act
    _sign_in(owner, member.username, PASSWORD)
    # Assert
    assert _signed_in_as(owner, member)


def test_one_address_guessing_many_accounts_is_locked(member, settings):
    # Arrange
    settings.LOGIN_THROTTLE = {**settings.LOGIN_THROTTLE, "ip_limit": 3}
    client = Client()
    for name in ("a1", "a2", "a3"):
        _fail(client, name, 1)
    # Act
    _sign_in(client, member.username, PASSWORD)
    # Assert
    assert not _signed_in_as(client, member)


def test_token_mint_is_refused_while_the_account_is_locked(member):
    # Arrange
    client = Client()
    _fail(client, member.username, 5)
    # Act
    response = client.post(
        "/api/me/token/",
        {"username": member.username, "password": PASSWORD},
        content_type="application/json",
        REMOTE_ADDR=ATTACKER_IP,
    )
    # Assert
    assert response.status_code == 401


def test_password_check_endpoint_is_gone(member):
    # Arrange
    client = Client()
    # Act
    response = client.post(
        "/auth/api/login/",
        {"username": member.username, "password": PASSWORD},
        content_type="application/json",
    )
    # Assert
    assert response.status_code == 404


def test_switching_between_username_and_email_shares_one_budget(member):
    # Arrange: 3 guesses by username, 2 by e-mail in another case
    client = Client()
    _fail(client, member.username, 3)
    _fail(client, member.email.upper(), 2)
    # Act
    _sign_in(client, member.username, PASSWORD)
    # Assert
    assert not _signed_in_as(client, member)


def test_pending_signup_password_is_not_checked_while_locked():
    # Arrange: an unverified signup (the path that checks its own password)
    from apps.infra.auth_app.models import EmailVerification, PendingSignup

    pending = User.objects.create_user(
        username="pending",
        email="pending@example.org",
        password=PASSWORD,
        is_active=False,
    )
    PendingSignup.objects.create(user=pending, email=pending.email)
    EmailVerification.objects.create(user=pending, email=pending.email)
    client = Client()
    _fail(client, pending.username, 5)
    # Act
    response = _sign_in(client, pending.username, PASSWORD)
    # Assert: the lockout answer, not the verification redirect
    assert (response.status_code, LOCKED_TEXT in response.content.decode()) == (
        200,
        True,
    )


def test_operator_can_lift_an_account_lockout(member):
    # Arrange: the account bucket is full (failures from many addresses)
    for n in range(50):
        _fail(Client(), member.username, 1, ip=f"198.51.100.{n + 1}")
    owner = Client()
    _sign_in(owner, member.username, PASSWORD, ip=OTHER_IP)
    assert not _signed_in_as(owner, member)
    # Act
    call_command("unlock_sign_in", "--account", member.email)
    _sign_in(owner, member.username, PASSWORD, ip=OTHER_IP)
    # Assert
    assert _signed_in_as(owner, member)


def test_unlocking_the_account_lifts_the_owners_own_address_lock(member):
    # Arrange: the owner mistyped five times from their own address
    owner = Client()
    _fail(owner, member.username, 5)
    _sign_in(owner, member.username, PASSWORD)
    assert not _signed_in_as(owner, member)
    # Act: the operator unlocks by account only (no address known)
    call_command("unlock_sign_in", "--account", member.username)
    _sign_in(owner, member.username, PASSWORD)
    # Assert
    assert _signed_in_as(owner, member)


def test_failures_after_an_unlock_still_lock(member):
    # Arrange
    call_command("unlock_sign_in", "--account", member.username)
    client = Client()
    _fail(client, member.username, 5)
    # Act
    _sign_in(client, member.username, PASSWORD)
    # Assert
    assert not _signed_in_as(client, member)
