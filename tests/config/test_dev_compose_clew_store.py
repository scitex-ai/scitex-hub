#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The dev per-project Clew store is part of the dev compose, shaped like prod.

WHY THIS TEST EXISTS. Measured 2026-12-06: the dev hub's Clew store existed
only in a private override outside this repository, so a fresh dev deploy had
no store (claims did not render, account deletion could not finish its store
step) and nothing in the repository said dev needed one. hub PR #1367 made the
store part of the prod deployment; ``docker_dev/docker-compose.yml`` now has
the same ``clew_store`` service. These assertions pin that dev keeps the
properties that make the prod service safe, and that both run ONE bootstrap
script (test_prod_compose_clew_store.py pins the script's content).

THE LIMIT. This reads the repository's compose files. It cannot tell whether a
dev host has set ``COMPOSE_PROFILES=clew-store`` and the secrets.
"""

from __future__ import annotations

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
DOCKER = REPO / "deployment" / "docker"
DEV = DOCKER / "docker_dev" / "docker-compose.yml"
PROD = DOCKER / "docker_prod" / "docker-compose.yml"


def _services(compose: Path) -> dict:
    return yaml.safe_load(compose.read_text(encoding="utf-8"))["services"]


def _store() -> dict:
    return _services(DEV)["clew_store"]


def _volume_sources(service: dict) -> set[str]:
    return {str(v).split(":", 1)[0] for v in service.get("volumes", [])}


def _environment_keys(service: dict) -> set[str]:
    return {str(item).split("=", 1)[0] for item in service.get("environment", [])}


def test_dev_store_is_a_separate_postgres_service():
    # Arrange
    services = _services(DEV)
    # Act
    image = services["clew_store"]["image"]
    # Assert
    assert image == services["postgres"]["image"]


def test_dev_store_has_its_own_data_volume():
    # Arrange
    services = _services(DEV)
    # Act
    shared = _volume_sources(services["clew_store"]) & _volume_sources(
        services["postgres"]
    )
    # Assert
    assert shared == set()


def test_dev_store_publishes_no_port():
    # Arrange
    store = _store()
    # Act
    ports = store.get("ports", [])
    # Assert
    assert ports == []


def test_dev_store_does_not_receive_every_app_secret():
    # Arrange
    store = _store()
    # Act
    env_file = store.get("env_file")
    # Assert
    assert env_file is None


def test_dev_store_is_enabled_by_the_same_profile_as_prod():
    # Arrange
    prod = _services(PROD)["clew_store"]
    # Act
    profiles = _store().get("profiles")
    # Assert
    assert profiles == prod["profiles"] == ["clew-store"]


def test_dev_store_takes_the_same_keys_as_prod():
    # Arrange
    prod = _services(PROD)["clew_store"]
    # Act
    keys = _environment_keys(_store())
    # Assert
    assert keys == _environment_keys(prod)


def test_dev_store_runs_the_prod_bootstrap_on_init_and_on_demand():
    # Arrange
    store = _store()
    # Act
    mounts = {
        str(v).split(":")[1]: (DEV.parent / str(v).split(":")[0]).resolve()
        for v in store["volumes"]
        if "bootstrap" in str(v)
    }
    # Assert
    script = (DOCKER / "docker_prod" / "clew-store" / "bootstrap.sh").resolve()
    assert mounts == {
        "/docker-entrypoint-initdb.d/10-clew-store-bootstrap.sh": script,
        "/usr/local/bin/clew-store-bootstrap": script,
    }


def test_dev_store_volume_is_declared():
    # Arrange
    compose = yaml.safe_load(DEV.read_text(encoding="utf-8"))
    # Act
    declared = "clew_store_data" in (compose.get("volumes") or {})
    # Assert
    assert declared


# EOF
