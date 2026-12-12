"""Switching between linked accounts from the header menu.

Each test is one attacker move against the rules in
apps/infra/auth_app/account_switching/__init__.py: linking without both
passwords, switching into an unlinked account (IDOR), unlinking someone
else's link, a stale link after a password change, a missing CSRF token,
session fixation, and entering a staff account without its password.

Real URLconf, real ORM, real sessions; no mocks.
"""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client

from apps.infra.auth_app.account_switching.models import (
    AccountLink,
    AccountSwitchEvent,
)
from apps.infra.auth_app.account_switching.second_factor import (
    second_factor_required,
)
from apps.infra.auth_app.account_switching.service import MAX_FAILURES

pytestmark = [pytest.mark.security, pytest.mark.django_db]

PASSWORD_A = "Owner-Horse-Battery-41"  # pragma: allowlist secret
PASSWORD_B = "Demo-Horse-Battery-42"  # pragma: allowlist secret
PASSWORD_C = "Other-Horse-Battery-43"  # pragma: allowlist secret
PASSWORD_STAFF = "Staff-Horse-Battery-44"  # pragma: allowlist secret

LINK = "/auth/accounts/link/"
UNLINK = "/auth/accounts/unlink/"
SWITCH = "/auth/accounts/switch/"


@pytest.fixture(autouse=True)
def _clear_throttle():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def owner():
    return User.objects.create_user("switch-owner", password=PASSWORD_A)


@pytest.fixture
def demo():
    return User.objects.create_user("switch-demo", password=PASSWORD_B)


@pytest.fixture
def stranger():
    return User.objects.create_user("switch-stranger", password=PASSWORD_C)


@pytest.fixture
def staff():
    return User.objects.create_user(
        "switch-staff", password=PASSWORD_STAFF, is_staff=True
    )


def _client_for(user) -> Client:
    client = Client()
    client.force_login(user)
    return client


def _link(client, username, password, current_password):
    return client.post(
        LINK,
        {
            "username": username,
            "password": password,
            "current_password": current_password,
        },
    )


@pytest.fixture
def linked_client(owner, demo):
    client = _client_for(owner)
    _link(client, demo.username, PASSWORD_B, PASSWORD_A)
    return client


def _signed_in_id(client):
    return client.session.get("_auth_user_id")


# ── linking ────────────────────────────────────────────────────────────


def test_linking_with_both_passwords_creates_one_link(linked_client):
    # Arrange
    client = linked_client
    # Act
    count = AccountLink.objects.count()
    # Assert
    assert count == 1


def test_linking_without_the_current_password_is_refused(owner, demo):
    # Arrange
    client = _client_for(owner)
    # Act
    _link(client, demo.username, PASSWORD_B, "wrong-current")
    # Assert
    assert not AccountLink.objects.exists()


def test_linking_with_a_wrong_target_password_is_refused(owner, demo):
    # Arrange
    client = _client_for(owner)
    # Act
    _link(client, demo.username, "wrong-target", PASSWORD_A)
    # Assert
    assert not AccountLink.objects.exists()


def test_linking_an_account_to_itself_is_refused(owner):
    # Arrange
    client = _client_for(owner)
    # Act
    _link(client, owner.username, PASSWORD_A, PASSWORD_A)
    # Assert
    assert not AccountLink.objects.exists()


def test_repeated_wrong_passwords_lock_linking_for_a_while(owner, demo):
    # Arrange
    client = _client_for(owner)
    for _ in range(MAX_FAILURES):
        _link(client, demo.username, "wrong-target", PASSWORD_A)
    # Act
    _link(client, demo.username, PASSWORD_B, PASSWORD_A)
    # Assert
    assert not AccountLink.objects.exists()


def test_guesses_from_many_accounts_lock_the_target(owner, demo):
    # Arrange
    for i in range(MAX_FAILURES):
        guesser = User.objects.create_user(f"guesser-{i}", password=PASSWORD_C)
        _link(_client_for(guesser), demo.username, "wrong-target", PASSWORD_C)
    # Act
    _link(_client_for(owner), demo.username, PASSWORD_B, PASSWORD_A)
    # Assert
    assert not AccountLink.objects.exists()


def test_a_refused_link_is_audited(owner, demo):
    # Arrange
    client = _client_for(owner)
    # Act
    _link(client, demo.username, "wrong-target", PASSWORD_A)
    # Assert
    assert AccountSwitchEvent.objects.filter(
        actor=owner, action=AccountSwitchEvent.Action.REFUSED
    ).exists()


def test_linking_needs_a_signed_in_session(demo):
    # Arrange
    client = Client()
    # Act
    response = _link(client, demo.username, PASSWORD_B, PASSWORD_A)
    # Assert
    assert response.status_code == 302 and not AccountLink.objects.exists()


# ── switching ──────────────────────────────────────────────────────────


def test_switching_signs_in_as_the_linked_account(linked_client, demo):
    # Arrange
    client = linked_client
    # Act
    client.post(SWITCH, {"account": demo.pk})
    # Assert
    assert _signed_in_id(client) == str(demo.pk)


def test_switching_works_in_both_directions(linked_client, owner, demo):
    # Arrange
    client = linked_client
    client.post(SWITCH, {"account": demo.pk})
    # Act
    client.post(SWITCH, {"account": owner.pk})
    # Assert
    assert _signed_in_id(client) == str(owner.pk)


def test_switching_rotates_the_session_key(linked_client, demo):
    # Arrange
    client = linked_client
    before = client.session.session_key
    # Act
    client.post(SWITCH, {"account": demo.pk})
    # Assert
    assert client.session.session_key != before


def test_switching_rotates_the_csrf_token(linked_client, demo):
    # Arrange
    client = linked_client
    client.get("/auth/accounts/")
    before = client.cookies["csrftoken"].value
    # Act
    client.post(SWITCH, {"account": demo.pk})
    # Assert
    assert client.cookies["csrftoken"].value != before


def test_switching_writes_one_audit_row(linked_client, owner, demo):
    # Arrange
    client = linked_client
    # Act
    client.post(SWITCH, {"account": demo.pk})
    # Assert
    assert (
        AccountSwitchEvent.objects.filter(
            actor=owner, target=demo, action=AccountSwitchEvent.Action.SWITCH
        ).count()
        == 1
    )


def test_switching_into_an_unlinked_account_is_refused(owner, stranger):
    # Arrange
    client = _client_for(owner)
    # Act
    client.post(SWITCH, {"account": stranger.pk})
    # Assert
    assert _signed_in_id(client) == str(owner.pk)


def test_switching_into_an_unlinked_account_is_audited(owner, stranger):
    # Arrange
    client = _client_for(owner)
    # Act
    client.post(SWITCH, {"account": stranger.pk})
    # Assert
    assert AccountSwitchEvent.objects.filter(
        actor=owner, action=AccountSwitchEvent.Action.REFUSED
    ).exists()


def test_a_third_account_cannot_use_someone_elses_link(linked_client, demo, stranger):
    # Arrange
    client = _client_for(stranger)
    # Act
    client.post(SWITCH, {"account": demo.pk})
    # Assert
    assert _signed_in_id(client) == str(stranger.pk)


def test_switching_by_get_is_not_allowed(linked_client, demo):
    # Arrange
    client = linked_client
    # Act
    response = client.get(SWITCH, {"account": demo.pk})
    # Assert
    assert response.status_code == 405


def test_switching_without_a_csrf_token_is_forbidden(owner, demo):
    # Arrange
    setup = _client_for(owner)
    _link(setup, demo.username, PASSWORD_B, PASSWORD_A)
    client = Client(enforce_csrf_checks=True)
    client.force_login(owner)
    # Act
    response = client.post(SWITCH, {"account": demo.pk})
    # Assert
    assert response.status_code == 403


def test_a_password_change_ends_the_link(linked_client, demo):
    # Arrange
    demo.set_password("Changed-Horse-Battery-45")
    demo.save()
    # Act
    linked_client.post(SWITCH, {"account": demo.pk})
    # Assert
    assert _signed_in_id(linked_client) != str(demo.pk)


def test_an_inactive_account_cannot_be_switched_into(linked_client, demo):
    # Arrange
    User.objects.filter(pk=demo.pk).update(is_active=False)
    # Act
    linked_client.post(SWITCH, {"account": demo.pk})
    # Assert
    assert _signed_in_id(linked_client) != str(demo.pk)


# ── unlinking ──────────────────────────────────────────────────────────


def test_a_third_account_cannot_remove_someone_elses_link(
    linked_client, demo, stranger
):
    # Arrange
    client = _client_for(stranger)
    # Act
    client.post(UNLINK, {"account": demo.pk})
    # Assert
    assert AccountLink.objects.count() == 1


def test_either_side_can_remove_the_link(linked_client, owner):
    # Arrange
    demo_side = _client_for(User.objects.get(username="switch-demo"))
    # Act
    demo_side.post(UNLINK, {"account": owner.pk})
    # Assert
    assert not AccountLink.objects.exists()


# ── staff accounts ─────────────────────────────────────────────────────


@pytest.fixture
def staff_linked_client(owner, staff):
    client = _client_for(owner)
    _link(client, staff.username, PASSWORD_STAFF, PASSWORD_A)
    return client


def test_a_staff_account_is_not_entered_without_its_password(
    staff_linked_client, staff
):
    # Arrange
    client = staff_linked_client
    # Act
    client.post(SWITCH, {"account": staff.pk})
    # Assert
    assert _signed_in_id(client) != str(staff.pk)


def test_a_staff_account_with_a_wrong_password_is_refused(staff_linked_client, staff):
    # Arrange
    client = staff_linked_client
    # Act
    client.post(SWITCH, {"account": staff.pk, "password": "wrong"})
    # Assert
    assert _signed_in_id(client) != str(staff.pk)


def test_a_staff_account_is_entered_with_its_password(staff_linked_client, staff):
    # Arrange
    client = staff_linked_client
    # Act
    client.post(SWITCH, {"account": staff.pk, "password": PASSWORD_STAFF})
    # Assert
    assert _signed_in_id(client) == str(staff.pk)


# ── header menu ────────────────────────────────────────────────────────


def test_the_header_menu_offers_the_linked_account(linked_client, demo):
    # Arrange
    client = linked_client
    # Act
    html = client.get("/apps/").content.decode()
    # Assert
    assert f'data-account-switch="{demo.username}"' in html


def test_the_header_menu_offers_no_unlinked_account(owner, stranger):
    # Arrange
    client = _client_for(owner)
    # Act
    html = client.get("/apps/").content.decode()
    # Assert
    assert f'data-account-switch="{stranger.username}"' not in html


def test_no_second_factor_is_asked_without_two_factor_support(owner):
    # Arrange
    user = owner
    # Act
    required = second_factor_required(user)
    # Assert
    assert required is False
