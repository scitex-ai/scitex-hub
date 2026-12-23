#!/usr/bin/env python3
"""Development and production carry a ClamAV server, started only when wanted.

``services/file_scan.py`` sends it project files. It must stay inside the
compose network (it asks nobody who they are), must not take more of the machine
than it is given, and must read files as large as the Hub sends: a larger one
than its own limit it would call clean.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from tests.config._compose_helpers import environment

DOCKER = Path(__file__).resolve().parents[2] / "deployment/docker"
COMPOSE = {
    "dev": DOCKER / "docker_dev/docker-compose.yml",
    "prod": DOCKER / "docker_prod/docker-compose.yml",
}


@pytest.fixture(params=sorted(COMPOSE))
def compose(request):
    return yaml.safe_load(COMPOSE[request.param].read_text())


@pytest.fixture
def clamav(compose):
    return compose["services"]["clamav"]


def test_it_starts_only_with_its_profile(clamav):
    # Arrange
    # Act
    profiles = clamav["profiles"]
    # Assert
    assert profiles == ["clamav"]


def test_no_service_waits_for_it(compose):
    # Arrange: a dependency would start it without the profile, or stop the other
    services = compose["services"]
    # Act
    waiting = [
        n for n, s in services.items() if "clamav" in (s.get("depends_on") or ())
    ]
    # Assert
    assert waiting == []


def test_the_official_image_is_pinned(clamav):
    # Arrange
    # Act
    name, _, digest = clamav["image"].partition("@sha256:")
    # Assert
    assert (name.split(":")[0], len(digest)) == ("clamav/clamav", 64)


def test_it_is_not_published(clamav):
    # Arrange
    # Act
    reachable = [key for key in ("ports", "network_mode") if key in clamav]
    # Assert
    assert reachable == []


def test_it_is_on_the_workers_network(compose, clamav):
    # Arrange
    worker = compose["services"]["celery_worker"]
    # Act
    shared = set(clamav["networks"]) & set(worker["networks"])
    # Assert
    assert shared


def test_its_memory_and_processor_are_limited(clamav):
    # Arrange
    # Act
    limits = (clamav["mem_limit"], clamav["memswap_limit"], clamav["cpus"])
    # Assert
    assert limits == ("2g", "2g", 1)


@pytest.mark.parametrize("limit", ["StreamMaxLength", "MaxFileSize"])
def test_it_reads_files_as_large_as_the_hub_sends(clamav, limit):
    # Arrange
    env = environment(clamav)
    # Act
    value = env.get(f"CLAMD_CONF_{limit}")
    # Assert
    assert value == "${SCITEX_HUB_FILE_SCAN_MAX_MB:-100}M"


def test_the_hubs_own_limit_has_the_same_default():
    # Arrange
    text = (DOCKER / "envs/.env.example").read_text()
    # Act
    lines = text.splitlines()
    # Assert
    assert "SCITEX_HUB_FILE_SCAN_MAX_MB=100" in lines


def test_nobody_on_the_network_can_shut_it_down(clamav):
    # Arrange
    env = environment(clamav)
    # Act
    value = env.get("CLAMD_CONF_EnableShutdownCommand")
    # Assert
    assert value == "no"


def test_healthy_means_that_signatures_are_loaded(clamav):
    # Arrange
    # Act
    check = clamav["healthcheck"]["test"][1]
    # Assert: "ClamAV 1.5.5/28210/..." names them, and only once they are loaded
    assert "VERSION" in check and "/[1-9][0-9]*/" in check


def test_the_signatures_are_kept_in_a_volume(compose, clamav):
    # Arrange
    # Act
    volume = clamav["volumes"][0].split(":")
    # Assert
    assert (volume[1], volume[0] in compose["volumes"]) == ("/var/lib/clamav", True)


def test_production_starts_it_again_when_clamd_has_died():
    # Arrange: the container's first process outlives clamd
    services = yaml.safe_load(COMPOSE["prod"].read_text())["services"]
    # Act
    labels = services["clamav"]["labels"]
    # Assert
    assert labels == ["autoheal=true"]
