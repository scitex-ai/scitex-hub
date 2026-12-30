#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The production per-project Clew store is a dedicated, hardened service.

WHY THIS TEST EXISTS. Measured 2026-12-04: the editor compile on prod failed
for every manuscript with registered claims, because prod had no per-project
store at all. Dev had one, but only in a private override outside this repo,
so nothing in the repository said that prod needed it, or what shape it had to
have. The store is now part of ``docker_prod/docker-compose.yml``
(docs/deployment/clew-project-store.md). These assertions pin the properties
that make it safe:

* it is its OWN PostgreSQL with its OWN volume, never the app database;
* it publishes no port; it is reached only over scitex-network;
* it receives only the keys it uses, not every app secret (no ``env_file``);
* its bootstrap is mounted for first initialisation AND for idempotent reruns;
* the bootstrap hardens the database and gives the provisioner exactly the
  rights provisioning needs.

THE LIMIT. This reads the repository's compose file. It cannot tell whether a
host has set ``COMPOSE_PROFILES=clew-store`` and the secrets; the rollout steps
in the decision note cover that.
"""

from __future__ import annotations

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
PROD = REPO / "deployment" / "docker" / "docker_prod"
COMPOSE = PROD / "docker-compose.yml"
BOOTSTRAP = PROD / "clew-store" / "bootstrap.sh"


def _services() -> dict:
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]


def _store() -> dict:
    return _services()["clew_store"]


def _volume_sources(service: dict) -> set[str]:
    return {str(v).split(":", 1)[0] for v in service.get("volumes", [])}


def _bootstrap() -> str:
    return " ".join(BOOTSTRAP.read_text(encoding="utf-8").split())


def test_store_is_a_separate_postgres_service():
    # Arrange
    services = _services()
    # Act
    image = services["clew_store"]["image"]
    # Assert
    assert image == services["postgres"]["image"]


def test_store_has_its_own_data_volume():
    # Arrange
    services = _services()
    # Act
    shared = _volume_sources(services["clew_store"]) & _volume_sources(
        services["postgres"]
    )
    # Assert
    assert shared == set()


def test_store_publishes_no_port():
    # Arrange
    store = _store()
    # Act
    ports = store.get("ports", [])
    # Assert
    assert ports == []


def test_store_does_not_receive_every_app_secret():
    # Arrange
    store = _store()
    # Act
    env_file = store.get("env_file")
    # Assert
    assert env_file is None


def test_store_is_enabled_by_its_profile():
    # Arrange
    store = _store()
    # Act
    profiles = store.get("profiles")
    # Assert
    assert profiles == ["clew-store"]


def test_bootstrap_runs_on_first_initialisation_and_on_demand():
    # Arrange
    store = _store()
    # Act
    targets = {str(v).split(":")[1] for v in store["volumes"] if "bootstrap" in v}
    # Assert
    assert targets == {
        "/docker-entrypoint-initdb.d/10-clew-store-bootstrap.sh",
        "/usr/local/bin/clew-store-bootstrap",
    }


def test_bootstrap_revokes_database_access_from_public():
    # Arrange
    text = _bootstrap()
    # Act
    found = "REVOKE ALL ON DATABASE %I FROM PUBLIC" in text
    # Assert
    assert found


def test_bootstrap_provisioner_has_exactly_the_needed_attributes():
    # Arrange
    text = _bootstrap()
    # Act
    found = (
        "LOGIN NOSUPERUSER NOCREATEDB CREATEROLE NOREPLICATION NOBYPASSRLS "
        "NOINHERIT PASSWORD %L" in text
    )
    # Assert
    assert found


def test_bootstrap_lets_the_provisioner_grant_connect():
    # Arrange
    text = _bootstrap()
    # Act
    found = "GRANT CONNECT ON DATABASE %I TO %I WITH GRANT OPTION" in text
    # Assert
    assert found


def test_bootstrap_owner_cannot_log_in_or_bypass_rls():
    # Arrange
    text = _bootstrap()
    # Act
    found = (
        "ALTER ROLE %I NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
        "NOREPLICATION NOBYPASSRLS" in text
    )
    # Assert
    assert found


def test_bootstrap_reads_credentials_from_the_environment_not_argv():
    # Arrange
    text = _bootstrap()
    # Act
    found = (
        "\\getenv provisioner_password SCITEX_HUB_STORE_PROVISIONER_PASSWORD" in text
    )
    # Assert
    assert found


# EOF
