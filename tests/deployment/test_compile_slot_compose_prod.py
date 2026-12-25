#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/deployment/test_compile_slot_compose_prod.py

"""The compose files run locked-down workers for the Writer app's compiles.

The worker is uid 0 only to be a DIFFERENT user than the engine it starts, so
what it may do is pinned here: no network, a read-only root, no capability but
the three that changing the user and ending its processes need, and no folder of
the Hub but its own slot.
"""

from pathlib import Path

import pytest
import yaml

DOCKER = Path(__file__).resolve().parents[2] / "deployment/docker"
SLOTS = ("writer_slot_1", "writer_slot_2", "writer_slot_3", "writer_slot_4")
SPOOL = "/var/spool/scitex-writer-slots"


def _load(name):
    path = DOCKER / f"docker_{name}/docker-compose.yml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def compose():
    return _load("prod")


@pytest.fixture(scope="module", params=["prod", "dev"])
def either(request):
    return _load(request.param)


@pytest.mark.parametrize("slot", SLOTS)
@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("network_mode", "none"),
        ("read_only", True),
        ("cap_drop", ["ALL"]),
        ("cap_add", ["SETUID", "SETGID", "KILL"]),
        ("security_opt", ["no-new-privileges:true"]),
        ("restart", "always"),
        ("init", True),
        ("profiles", ["writer-slots"]),
    ],
)
def test_every_worker_is_locked_down(either, slot, key, value):
    # Arrange
    service = either["services"][slot]
    # Act
    declared = service.get(key)
    # Assert
    assert declared == value


@pytest.mark.parametrize("slot", SLOTS)
@pytest.mark.parametrize("key", ["environment", "env_file", "ports", "networks"])
def test_a_worker_gets_nothing_of_the_hub(either, slot, key):
    # Arrange
    service = either["services"][slot]
    # Act
    declared = service.get(key)
    # Assert
    assert declared is None


@pytest.mark.parametrize("slot", SLOTS)
def test_a_production_worker_sees_its_own_slot_only(compose, slot):
    # Arrange
    service = compose["services"][slot]
    # Act
    volumes = service["volumes"]
    # Assert
    assert volumes == [f"{slot}:/slot"]


@pytest.mark.parametrize("slot", SLOTS)
def test_a_development_worker_can_write_its_own_slot_only(slot):
    # Arrange
    service = _load("dev")["services"][slot]
    # Act
    writable = [volume for volume in service["volumes"] if not volume.endswith(":ro")]
    # Assert
    assert writable == [f"{slot}:/slot"]


@pytest.mark.parametrize("slot", SLOTS)
def test_a_worker_leaves_the_host_its_memory(either, slot):
    # Arrange
    service = either["services"][slot]
    # Act
    limits = service["mem_limit"], service["memswap_limit"], service["pids_limit"]
    # Assert
    assert limits == ("2g", "2g", 256)


@pytest.mark.parametrize("slot", SLOTS)
def test_the_web_server_comes_first_at_the_processor(either, slot):
    # Arrange
    default = 1024
    # Act
    share = either["services"][slot]["cpu_shares"]
    # Assert
    assert share < default


@pytest.mark.parametrize("slot", SLOTS)
def test_a_worker_runs_the_web_servers_image(compose, slot):
    # Arrange
    web = compose["services"]["django"]
    # Act
    image = compose["services"][slot]["image"]
    # Assert
    assert image == web["image"]


def test_django_shares_every_slot(either):
    # Arrange
    web = either["services"]["django"]
    # Act
    mounted = [v for v in web["volumes"] if str(v).startswith("writer_slot_")]
    # Assert
    assert mounted == [f"{slot}:{SPOOL}/{slot[-1]}" for slot in SLOTS]


def test_no_other_service_sees_a_slot(either):
    # Arrange
    expected = {"django", "writer_slot_init", *SLOTS}
    # Act
    seeing = {
        name
        for name, service in either["services"].items()
        for volume in service.get("volumes") or ()
        if "writer_slot_" in str(volume)
    }
    # Assert
    assert seeing == expected


def test_nothing_changes_until_the_setting_is_given(either):
    # Arrange
    web = either["services"]["django"]
    # Act
    named = [
        e for e in web["environment"] if e.startswith("SCITEX_WRITER_COMPILE_SLOTS=")
    ]
    # Assert
    assert named == ["SCITEX_WRITER_COMPILE_SLOTS=${SCITEX_WRITER_COMPILE_SLOTS:-}"]


def test_two_work_and_two_are_spare(either):
    # Arrange
    web = either["services"]["django"]
    # Act
    named = [
        e for e in web["environment"] if e.startswith("SCITEX_WRITER_COMPILE_AT_ONCE=")
    ]
    # Assert
    assert named == ["SCITEX_WRITER_COMPILE_AT_ONCE=${SCITEX_WRITER_COMPILE_AT_ONCE:-2}"]


def test_every_slot_is_made_ready_first(either):
    # Arrange
    init = either["services"]["writer_slot_init"]
    # Act
    made = " ".join(slot[-1] for slot in SLOTS)
    # Assert
    assert f"for s in {made};" in init["entrypoint"][-1]


@pytest.mark.parametrize("slot", SLOTS)
def test_the_slots_volume_is_declared(either, slot):
    # Arrange
    volumes = either["volumes"]
    # Act
    declared = slot in volumes
    # Assert
    assert declared


# EOF
