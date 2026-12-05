#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/deployment/test_compile_worker_compose.py

"""The dev compose's sandboxed writer compile workers start, and can take jobs.

Two defects this guards, both found before the workers ever ran:

1. The worker image has an ENTRYPOINT (``python3 /opt/scitex-writer/_pool.py``).
   A ``command:`` that repeats ``python3 <file>`` is APPENDED to it, the
   worker's argparse rejects the extra words, and every worker crash-loops.
   So ``entrypoint:`` names the worker file and ``command:`` must parse with
   the worker's OWN parser (``scitex_writer._rest._pool.build_parser``).
2. The workers run as uid 1000 and claim a job by renaming it; django runs as
   root in dev. Jobs must be handed to the workers' uid
   (``SCITEX_WRITER_COMPILE_SPOOL_OWNER``) and the spool volume must belong to
   it before any worker starts (``writer_compile_spool_init``).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from scitex_writer._rest import _pool

REPO_ROOT = Path(__file__).resolve().parents[2]
DEV_COMPOSE = REPO_ROOT / "deployment" / "docker" / "docker_dev" / "docker-compose.yml"
WORKERS = {"writer_compile_public": "public", "writer_compile_member": "member"}


@pytest.fixture(scope="module")
def services():
    """The dev compose services, anchors and merge keys resolved by the YAML load."""
    return yaml.safe_load(DEV_COMPOSE.read_text(encoding="utf-8"))["services"]


@pytest.mark.parametrize("name", sorted(WORKERS))
def test_the_worker_entrypoint_runs_the_mounted_pool_file(services, name):
    # Arrange
    service = services[name]
    # Act
    entrypoint = service.get("entrypoint")
    # Assert
    assert entrypoint == [
        "python3",
        "/scitex-writer/src/scitex_writer/_rest/_pool.py",
    ], f"{name}: entrypoint must name the worker file, command only its args"


@pytest.mark.parametrize("name", sorted(WORKERS))
def test_the_worker_command_parses_with_the_worker_parser(services, name):
    # Arrange
    command = services[name]["command"]
    # Act
    args = _pool.build_parser().parse_args(command)
    # Assert
    assert (args.spool, args.pool) == ("/spool", WORKERS[name])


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
    worker_uid = services["writer_compile_public"]["user"]
    # Act
    script = " ".join(init["entrypoint"])
    # Assert
    assert (worker_uid, f"chown {worker_uid} /spool" in script, init["user"]) == (
        "1000:1000",
        True,
        "0:0",
    )


def test_django_hands_each_job_to_the_worker_uid(services):
    # Arrange
    env = services["django"]["environment"]
    worker_uid = services["writer_compile_public"]["user"]
    # Act
    owner = next(
        (
            e.split("=", 1)[1]
            for e in env
            if e.startswith("SCITEX_WRITER_COMPILE_SPOOL_OWNER=")
        ),
        None,
    )
    # Assert
    assert (owner, worker_uid) == ("1000:1000", "1000:1000")


# EOF
