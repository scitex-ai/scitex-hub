#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CI's throwaway PostgreSQL services run without durability.

Measured 2026-12-04: on an I/O-saturated runner host the job's postgres
service waited 660-880 ms per fsync, the full suite ran into the 90-minute job
limit, and one service container died mid-run. These databases live for one
job, so the pytest jobs keep PGDATA on tmpfs and turn fsync off, and the
helper fails the job unless the settings read back "off".
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
HELPER = ".github/ci/postgres_nondurable.py"
# postgres:16's PGDATA; the tmpfs must cover exactly the data directory.
PGDATA = "/var/lib/postgresql/data"

# (workflow, job, step that runs pytest against the service)
PYTEST_POSTGRES_JOBS = [
    ("pytest-matrix-on-ubuntu-py3-11-3-12-3-13.yml", "test", "Run tests"),
    (
        "pytest-matrix-on-ubuntu-py3-11-3-12-3-13.yml",
        "prod-runtime-mail",
        "Run the mail tests",
    ),
    ("tests.yml", "terminal-tests", "Run terminal tests"),
    ("tests.yml", "security-regression", "Run security regression suite"),
]


def _tmpfs(service: dict) -> dict:
    """``{place: its options}`` of a service's file systems in memory."""
    words = str(service.get("options", "")).split()
    mounts = [value for flag, value in zip(words, words[1:]) if flag == "--tmpfs"]
    return {place: how for place, _, how in (m.partition(":") for m in mounts)}


def _postgres_services() -> list:
    """``(workflow::job, service)`` of every PostgreSQL service of every workflow."""
    found = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for name, job in (yaml.safe_load(path.read_text()).get("jobs") or {}).items():
            for service in (job.get("services") or {}).values():
                if "postgres" in str(service.get("image", "")):
                    found.append((f"{path.name}::{name}", service))
    return found


def _job(workflow: str, job: str) -> dict:
    return yaml.safe_load((WORKFLOWS / workflow).read_text())["jobs"][job]


@pytest.mark.parametrize("workflow,job,step", PYTEST_POSTGRES_JOBS)
def test_postgres_data_directory_is_on_tmpfs(workflow, job, step):
    # Arrange
    service = _job(workflow, job)["services"]["postgres"]
    # Act
    places = _tmpfs(service)
    # Assert
    assert PGDATA in places


@pytest.mark.parametrize("workflow,job,step", PYTEST_POSTGRES_JOBS)
def test_postgres_keeps_its_data_directory_under_the_tmpfs(workflow, job, step):
    # Arrange
    service = _job(workflow, job)["services"]["postgres"]
    # Act
    pgdata = (service.get("env") or {}).get("PGDATA", PGDATA)
    # Assert
    assert pgdata == PGDATA, "PGDATA moved off the tmpfs mount"


@pytest.mark.parametrize("workflow,job,step", PYTEST_POSTGRES_JOBS)
def test_fsync_is_turned_off_before_pytest_runs(workflow, job, step):
    # Arrange
    steps = _job(workflow, job)["steps"]
    run = next(s for s in steps if s.get("name") == step)["run"]
    # Act
    helper_at = run.find(HELPER)
    pytest_at = run.find("-m pytest")
    # Assert
    assert 0 <= helper_at < pytest_at, f"{workflow}::{job} must call {HELPER} first"


@pytest.mark.parametrize(
    "service",
    [service for _, service in _postgres_services()],
    ids=[where for where, _ in _postgres_services()],
)
def test_no_workflow_writes_its_throwaway_database_to_a_disk(service):
    # Arrange
    # Act
    how = _tmpfs(service).get(PGDATA)
    # Assert
    assert how == "rw,size=4g", "in memory, and never more than 4 GB of it"


def test_a_database_that_is_kept_stays_durable():
    # Arrange: what dev, staging and production start
    shortcuts = {}
    # Act
    for path in sorted((ROOT / "deployment").rglob("*compose*.yml")):
        services = (yaml.safe_load(path.read_text()) or {}).get("services") or {}
        for name, service in services.items():
            said = f"{service.get('command')} {service.get('tmpfs')}"
            if "postgres" in str(service.get("image", "")) and (
                "fsync" in said or PGDATA in said or "synchronous_commit" in said
            ):
                shortcuts[f"{path.name}::{name}"] = said
    # Assert
    assert shortcuts == {}


def test_the_scan_covers_every_pytest_job_with_a_postgres_service():
    # Arrange
    declared = {(w, j) for w, j, _ in PYTEST_POSTGRES_JOBS}
    found = set()
    # Act
    for workflow in {w for w, _, _ in PYTEST_POSTGRES_JOBS}:
        jobs = yaml.safe_load((WORKFLOWS / workflow).read_text())["jobs"]
        for key, job in jobs.items():
            if "postgres" in (job.get("services") or {}):
                found.add((workflow, key))
    # Assert
    assert found == declared


def test_the_helper_turns_off_all_three_and_fails_closed():
    # Arrange
    source = (ROOT / HELPER).read_text()
    # Act
    observed = (
        'NON_DURABLE = ("fsync", "full_page_writes", "synchronous_commit")' in source,
        "ALTER SYSTEM SET" in source,
        "pg_reload_conf()" in source,
        'observed[setting] != "off"' in source,
        "return 1" in source,
    )
    # Assert
    assert observed == (True, True, True, True, True)
