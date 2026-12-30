#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/deployment/test_compile_worker_compose_prod.py

"""The prod compose runs the sandboxed writer compile workers, and django uses them.

Without ``SCITEX_WRITER_COMPILE_SPOOL`` in django's environment the Writer API
answers 503 "PDF compilation is not configured on this host"; without workers
polling that spool every job waits until it expires. Prod differs from dev in
three ways this file pins:

1. No source tree is mounted: the worker runs the ``_pool.py`` baked into an
   image built from a pinned scitex-writer commit, so ``entrypoint:`` is left
   to the image and ``command:`` must parse with the worker's own parser.
2. django runs as uid 1000 (``exec gosu scitex``), the workers' uid, and
   ``SCITEX_WRITER_COMPILE_SPOOL_OWNER`` says so.
3. The pool is small (one public, one member) because nas-03 is busy.

The sandbox (no network, read-only root, no capabilities, non-root, bounded
resources) is checked on every worker.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml
from scitex_writer._rest import _pool

REPO_ROOT = Path(__file__).resolve().parents[2]
PROD_DIR = REPO_ROOT / "deployment" / "docker" / "docker_prod"
PROD_COMPOSE = PROD_DIR / "docker-compose.yml"
WORKERS = {"writer_compile_public": "public", "writer_compile_member": "member"}
SPOOL_IN_DJANGO = "/var/spool/scitex-writer-compiles"
WORKER_UID = "1000:1000"


@pytest.fixture(scope="module")
def compose():
    """The prod compose file, anchors and merge keys resolved by the YAML load."""
    return yaml.safe_load(PROD_COMPOSE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def services(compose):
    return compose["services"]


def _env(service: dict) -> dict:
    return dict(e.split("=", 1) for e in service.get("environment") or [])


@pytest.mark.parametrize("name", sorted(WORKERS))
def test_the_worker_runs_the_image_entrypoint(services, name):
    # Arrange
    service = services[name]
    # Act
    entrypoint = service.get("entrypoint")
    # Assert
    assert entrypoint is None, f"{name}: prod runs the pool file baked in the image"


@pytest.mark.parametrize("name", sorted(WORKERS))
def test_the_worker_command_parses_with_the_worker_parser(services, name):
    # Arrange
    command = services[name]["command"]
    # Act
    args = _pool.build_parser().parse_args(command)
    # Assert
    assert (args.spool, args.pool) == ("/spool", WORKERS[name])


@pytest.mark.parametrize("name", sorted(WORKERS))
def test_the_worker_image_is_built_from_a_pinned_writer_commit(services, name):
    # Arrange
    build = services[name]["build"]
    # Act
    pinned = re.fullmatch(
        r"https://github\.com/scitex-ai/scitex-writer\.git#[0-9a-f]{40}",
        build["context"],
    )
    tag = services[name]["image"].rsplit(":", 1)[1]
    # Assert
    assert (
        bool(pinned),
        build["dockerfile"],
        bool(re.fullmatch(r"\d+\.\d+\.\d+", tag)),
    ) == (True, "scripts/containers/Dockerfile.compile-worker", True)


@pytest.mark.parametrize("name", sorted(WORKERS))
def test_the_worker_mounts_only_the_spool(services, name):
    # Arrange
    service = services[name]
    # Act
    volumes = service["volumes"]
    # Assert
    assert volumes == ["writer_compile_spool:/spool"]


@pytest.mark.parametrize("name", sorted(WORKERS))
def test_the_worker_is_sandboxed(services, name):
    # Arrange
    s = services[name]
    # Act
    sandbox = {
        "network_mode": s.get("network_mode"),
        "read_only": s.get("read_only"),
        "tmpfs": s.get("tmpfs"),
        "cap_drop": s.get("cap_drop"),
        "security_opt": s.get("security_opt"),
        "user": s.get("user"),
        "init": s.get("init"),
        "bounded": all(s.get(k) for k in ("pids_limit", "mem_limit", "cpus")),
    }
    # Assert
    assert sandbox == {
        "network_mode": "none",
        "read_only": True,
        "tmpfs": ["/tmp:size=512m"],
        "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges:true"],
        "user": WORKER_UID,
        "init": True,
        "bounded": True,
    }


def test_prod_runs_one_worker_per_pool(services):
    # Arrange
    workers = {n: services[n] for n in WORKERS}
    # Act
    replicas = {n: s["deploy"]["replicas"] for n, s in workers.items()}
    # Assert
    assert replicas == {"writer_compile_member": 1, "writer_compile_public": 1}


@pytest.mark.parametrize("name", sorted(WORKERS))
def test_the_workers_wait_for_the_spool_to_be_theirs(services, name):
    # Arrange
    depends = services[name].get("depends_on") or {}
    # Act
    condition = (depends.get("writer_compile_spool_init") or {}).get("condition")
    # Assert
    assert condition == "service_completed_successfully"


def test_the_spool_init_hands_the_volume_to_the_worker_uid(services):
    # Arrange
    init = services["writer_compile_spool_init"]
    # Act
    script = " ".join(init["entrypoint"])
    # Assert
    assert (
        f"chown {WORKER_UID} /spool" in script,
        init["user"],
        init["network_mode"],
        init["image"],
    ) == (True, "0:0", "none", services["writer_compile_public"]["image"])


def test_django_points_the_writer_api_at_the_spool(services):
    # Arrange
    django = services["django"]
    # Act
    env = _env(django)
    # Assert
    assert (
        env.get("SCITEX_WRITER_COMPILE_SPOOL"),
        f"writer_compile_spool:{SPOOL_IN_DJANGO}" in django["volumes"],
    ) == (SPOOL_IN_DJANGO, True)


def test_django_hands_each_job_to_the_worker_uid(services):
    # Arrange
    env = _env(services["django"])
    # Act
    owner = env.get("SCITEX_WRITER_COMPILE_SPOOL_OWNER")
    # Assert
    assert (owner, services["writer_compile_public"]["user"]) == (
        WORKER_UID,
        WORKER_UID,
    )


def test_prod_django_runs_as_the_worker_uid():
    """No chown needed in prod: the web process already is uid 1000."""
    # Arrange
    dockerfile = (PROD_DIR / "Dockerfile.prod").read_text(encoding="utf-8")
    root_init = (PROD_DIR / "root-init.sh").read_text(encoding="utf-8")
    # Act
    uid = re.search(r"useradd -m -u (\d+) scitex", dockerfile)
    # Assert
    assert (
        uid and uid.group(1),
        "exec gosu scitex" in root_init,
    ) == (WORKER_UID.split(":")[0], True)


def test_the_spool_volume_is_declared(compose):
    # Arrange
    volumes = compose["volumes"]
    # Act
    volume = volumes.get("writer_compile_spool")
    # Assert
    assert volume == {"driver": "local"}


# EOF
