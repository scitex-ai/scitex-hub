"""Notifications are off until a key is given; asking the keeper is off by itself."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
)
from django.core.exceptions import ImproperlyConfigured

from config.settings.settings_push import read_vapid_keys, vapid_contact

ROOT = Path(__file__).resolve().parents[2]
NAME = "SCITEX_HUB_PUSH_VAPID_KEY_FILE"
MOUNT = (
    "${SCITEX_HUB_PUSH_VAPID_KEY_HOST_FILE:-/dev/null}"
    ":/run/secrets/scitex-hub-push-vapid-key:ro"
)


def _pem(key) -> bytes:
    return key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())


@pytest.mark.parametrize("environ", [{}, {NAME: ""}, {NAME: "/dev/null"}])
def test_no_key_means_off(environ):
    # Arrange
    # Act
    keys = read_vapid_keys(environ)
    # Assert
    assert keys == ("", "")


def test_the_public_key_is_what_a_browser_wants(tmp_path):
    # Arrange
    path = tmp_path / "key.pem"
    path.write_bytes(_pem(ec.generate_private_key(ec.SECP256R1())))
    # Act
    _private, public = read_vapid_keys({NAME: str(path)})
    # Assert
    assert (len(public), public[0]) == (87, "B")


@pytest.mark.parametrize(
    "content",
    [
        b"not a key",
        _pem(rsa.generate_private_key(65537, 2048)),
        _pem(ec.generate_private_key(ec.SECP384R1())),
    ],
    ids=["text", "rsa", "another curve"],
)
def test_a_file_that_is_no_such_key_stops_the_start(tmp_path, content):
    # Arrange
    path = tmp_path / "key.pem"
    path.write_bytes(content)
    refused = pytest.raises(ImproperlyConfigured, match="P-256 private key")
    # Act
    # Assert
    with refused:
        read_vapid_keys({NAME: str(path)})


def test_a_missing_file_stops_the_start(tmp_path):
    # Arrange
    refused = pytest.raises(ImproperlyConfigured, match="not readable")
    # Act
    # Assert
    with refused:
        read_vapid_keys({NAME: str(tmp_path / "none.pem")})


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        ({"SCITEX_HUB_SITE_URL": "https://hub.example"}, "https://hub.example"),
        (
            {
                "SCITEX_HUB_SITE_URL": "https://hub.example",
                "SCITEX_HUB_PUSH_VAPID_CONTACT": "mailto:a@hub.example",
            },
            "mailto:a@hub.example",
        ),
    ],
)
def test_the_contact_is_the_given_one_or_the_site(environ, expected):
    # Arrange
    # Act
    contact = vapid_contact(environ)
    # Assert
    assert contact == expected


@pytest.mark.parametrize(("value", "scheduled"), [("", "None"), ("1", "60.0")])
def test_the_keeper_is_asked_on_a_schedule_only_when_switched_on(value, scheduled):
    # Arrange
    code = (
        "from config.settings.settings_celery import CELERY_BEAT_SCHEDULE as s;"
        "print(s.get('announce-keeper-requests', {}).get('schedule'))"
    )
    environ = {
        **os.environ,
        "SCITEX_HUB_KEEPER_NOTIFY_ENABLED": value,
        "SCITEX_HUB_KEEPER_NOTIFY_INTERVAL_SECONDS": "",
    }
    # Act
    run = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=environ,
        capture_output=True,
        text=True,
        timeout=60,
    )
    # Assert
    assert run.stdout.split()[-1:] == [scheduled], run.stderr


@pytest.mark.parametrize("deployment", ["docker_prod", "docker_dev"])
def test_the_key_reaches_only_the_web_and_the_worker(deployment):
    # Arrange
    compose = ROOT / "deployment/docker" / deployment / "docker-compose.yml"
    services = yaml.safe_load(compose.read_text(encoding="utf-8"))["services"]
    # Act
    holders = [n for n, s in services.items() if MOUNT in (s.get("volumes") or [])]
    # Assert
    assert holders == ["django", "celery_worker"]


def test_the_way_to_the_keeper_reaches_only_the_worker_and_is_empty_by_default():
    # Arrange
    compose = ROOT / "deployment/docker/docker_prod/docker-compose.yml"
    services = yaml.safe_load(compose.read_text(encoding="utf-8"))["services"]
    mount = (
        "${SCITEX_HUB_KEEPER_NOTIFY_HOST_DIR:-/dev/null}"
        ":/run/secrets/scitex-hub-keeper-notify:ro"
    )
    # Act
    holders = [n for n, s in services.items() if mount in (s.get("volumes") or [])]
    # Assert
    assert holders == ["celery_worker"]
