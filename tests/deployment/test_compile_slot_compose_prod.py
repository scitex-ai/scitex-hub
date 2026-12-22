#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/deployment/test_compile_slot_compose_prod.py

"""The prod compose runs one locked-down worker for project compiles.

The worker is uid 0 only to be a DIFFERENT user than the engine it starts, so
what it may do is pinned here: no network, a read-only root, no capability but
the three that changing the user and ending its processes need, and no folder of
the Hub but its own slot.
"""

from pathlib import Path

import pytest
import yaml

COMPOSE = (
    Path(__file__).resolve().parents[2]
    / "deployment/docker/docker_prod/docker-compose.yml"
)


@pytest.fixture(scope="module")
def compose():
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


@pytest.fixture
def worker(compose):
    return compose["services"]["writer_slot_1"]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("network_mode", "none"),
        ("read_only", True),
        ("cap_drop", ["ALL"]),
        ("cap_add", ["SETUID", "SETGID", "KILL"]),
        ("security_opt", ["no-new-privileges:true"]),
        ("volumes", ["writer_slot_1:/slot"]),
        ("restart", "always"),
    ],
)
def test_the_worker_is_locked_down(worker, key, value):
    # Arrange
    service = worker
    # Act
    declared = service.get(key)
    # Assert
    assert declared == value


@pytest.mark.parametrize("key", ["environment", "env_file", "ports", "networks"])
def test_the_worker_gets_nothing_of_the_hub(worker, key):
    # Arrange
    service = worker
    # Act
    declared = service.get(key)
    # Assert
    assert declared is None


def test_the_worker_runs_the_web_servers_image(compose, worker):
    # Arrange
    web = compose["services"]["django"]
    # Act
    image = worker["image"]
    # Assert
    assert image == web["image"]


def test_django_shares_the_slot_it_names(compose):
    # Arrange
    web = compose["services"]["django"]
    named = [
        entry.split("=", 1)[1]
        for entry in web["environment"]
        if entry.startswith("SCITEX_WRITER_COMPILE_SLOTS=")
    ]
    # Act
    mounted = [v.split(":")[1] for v in web["volumes"] if v.startswith("writer_slot_")]
    # Assert
    assert mounted == named


def test_the_slots_volume_is_declared(compose):
    # Arrange
    volumes = compose["volumes"]
    # Act
    declared = "writer_slot_1" in volumes
    # Assert
    assert declared
