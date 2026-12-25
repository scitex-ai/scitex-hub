"""Failed API-key presentations are counted per client address and capped.

Once one address has presented ``API_KEY_FAILED_LIMIT`` failing keys within
the window, every further key from it is refused without a lookup, while
other addresses are unaffected. Each failure is logged with its reason and
address but never with the presented key value.
"""

import logging

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import override_settings

from apps.client_ip import UNKNOWN_IP, get_scope_client_ip
from apps.infra.accounts_app.auth import (
    KEY_INVALID,
    KEY_THROTTLED,
    resolve_api_key,
)
from apps.infra.accounts_app.models import APIKey

pytestmark = [pytest.mark.security, pytest.mark.django_db]

LIMIT = 3
ATTACKER = "203.0.113.7"
BYSTANDER = "198.51.100.9"
WRONG = "scitex_" + "0" * 64


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def usable_key():
    user = User.objects.create_user(username="throttle-owner", password=None)
    _key, raw = APIKey.create_key(user=user, name="throttle")
    return raw


def _exhaust(ip):
    for _ in range(LIMIT):
        resolve_api_key(WRONG, ip)


@override_settings(API_KEY_FAILED_LIMIT=LIMIT)
def test_failures_below_limit_still_get_a_lookup():
    # Arrange
    for _ in range(LIMIT - 1):
        resolve_api_key(WRONG, ATTACKER)
    # Act
    verdict = resolve_api_key(WRONG, ATTACKER)
    # Assert
    assert verdict == (None, KEY_INVALID)


@override_settings(API_KEY_FAILED_LIMIT=LIMIT)
def test_address_over_limit_is_refused_even_with_a_good_key(usable_key):
    # Arrange
    _exhaust(ATTACKER)
    # Act
    verdict = resolve_api_key(usable_key, ATTACKER)
    # Assert
    assert verdict == (None, KEY_THROTTLED)


@override_settings(API_KEY_FAILED_LIMIT=LIMIT)
def test_other_addresses_are_unaffected(usable_key):
    # Arrange
    _exhaust(ATTACKER)
    # Act
    key, _reason = resolve_api_key(usable_key, BYSTANDER)
    # Assert
    assert key is not None


@override_settings(API_KEY_FAILED_LIMIT=LIMIT)
def test_successful_lookups_do_not_count(usable_key):
    # Arrange
    for _ in range(LIMIT * 2):
        resolve_api_key(usable_key, BYSTANDER)
    # Act
    key, _reason = resolve_api_key(usable_key, BYSTANDER)
    # Assert
    assert key is not None


def test_failure_log_names_reason_and_address_but_not_the_key(caplog):
    # Arrange
    caplog.set_level(logging.WARNING, logger="scitex_hub.api_key.auth")
    # Act
    resolve_api_key(WRONG, ATTACKER)
    # Assert
    text = caplog.text
    assert (KEY_INVALID in text, ATTACKER in text, WRONG in text) == (
        True,
        True,
        False,
    )


@override_settings(API_KEY_FAILED_LIMIT=LIMIT)
def test_unknown_address_is_never_throttled(usable_key):
    # Arrange: requests without a parseable peer must not share one bucket
    _exhaust(UNKNOWN_IP)
    # Act
    key, _reason = resolve_api_key(usable_key, UNKNOWN_IP)
    # Assert
    assert key is not None


def test_websocket_scope_address_uses_the_peer():
    # Arrange: an untrusted peer cannot choose its bucket with a header
    scope = {"client": (ATTACKER, 5000), "headers": [(b"x-real-ip", b"10.9.9.9")]}
    # Act
    address = get_scope_client_ip(scope)
    # Assert
    assert address == ATTACKER


def test_websocket_scope_address_honours_a_trusted_proxy():
    # Arrange
    scope = {"client": ("127.0.0.1", 5000), "headers": [(b"x-real-ip", BYSTANDER.encode())]}
    # Act
    address = get_scope_client_ip(scope)
    # Assert
    assert address == BYSTANDER
