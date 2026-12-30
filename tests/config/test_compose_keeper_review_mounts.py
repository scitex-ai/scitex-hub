#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The keeper review key reaches the web container, and only when configured.

An unconfigured deployment must still start (every host path defaults to
/dev/null) and must not claim a connection: compose itself sets no relay
command, so the page answers "Keeper not connected"
(tests/config/test_keeper_console_mount.py covers the page).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deployment/docker/docker_prod/docker-compose.yml"
ENV_EXAMPLE = ROOT / "deployment/docker/envs/.env.example"
MOUNTS = {
    "SCITEX_HUB_KEEPER_REVIEW_KEY_HOST_FILE": "scitex-hub-keeper-review-key",
    "SCITEX_HUB_KEEPER_REVIEW_SSH_CONFIG_HOST_FILE": "scitex-hub-keeper-review-ssh-config",
    "SCITEX_HUB_KEEPER_REVIEW_KNOWN_HOSTS_HOST_FILE": "scitex-hub-keeper-review-known-hosts",
}


@pytest.fixture(scope="module")
def services():
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]


def _holders(services, text):
    return [n for n, s in services.items() if any(text in str(v) for v in s.get("volumes") or [])]


@pytest.mark.parametrize(("variable", "name"), MOUNTS.items())
def test_mount_is_read_only_and_empty_by_default(services, variable, name):
    # Arrange
    expected = f"${{{variable}:-/dev/null}}:/run/secrets/{name}:ro"
    # Act
    volumes = services["django"]["volumes"]
    # Assert
    assert expected in volumes


@pytest.mark.parametrize("name", MOUNTS.values())
def test_only_the_web_service_holds_the_review_files(services, name):
    # Arrange
    target = f"/run/secrets/{name}"
    # Act
    holders = _holders(services, target)
    # Assert
    assert holders == ["django"]


def test_compose_sets_no_relay_so_an_unconfigured_site_is_not_connected(services):
    # Arrange
    setting = "SCITEX_SECURITY_KEEPER_REVIEW_RELAY"
    # Act
    environment = str(services["django"].get("environment"))
    # Assert
    assert setting not in environment


@pytest.mark.parametrize("variable", [*MOUNTS, "SCITEX_SECURITY_KEEPER_REVIEW_RELAY"])
def test_example_env_file_leaves_the_setting_empty(variable):
    # Arrange
    lines = ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
    # Act
    present = f"{variable}=" in lines
    # Assert
    assert present
