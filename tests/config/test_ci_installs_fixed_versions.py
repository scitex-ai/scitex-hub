#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/config/test_ci_installs_fixed_versions.py
"""Pull requests install fixed package versions; one daily run the newest.

On 2026-12-24 four package releases in one night each turned every open pull
request red, because CI installed whatever was newest. Every step that
installs the Hub or one of our packages now names .github/ci/constraints.txt.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
CONSTRAINTS = ".github/ci/constraints.txt"
UNLESS_NEWEST = "${{ !inputs.newest_packages && '" + CONSTRAINTS + "' || '' }}"
CALLED_DAILY = {
    "pytest-matrix-on-ubuntu-py3-11-3-12-3-13.yml",
    "project-create-every-template.yml",
}
OWN_VERSION = {
    "scitex-sdk-ui-lint.yml": "lints with the rules of one exact SDK release",
}
INSTALL = re.compile(r"^\s*(?:if )?\S*(uv )?pip install (?=.*(?:-e |scitex))", re.M)


def _load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _triggers(name: str) -> dict:
    workflow = _load(name)
    return workflow.get("on", workflow.get(True))


def _install_steps():
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        for key, job in _load(path.name)["jobs"].items():
            for step in job.get("steps") or []:
                match = INSTALL.search(step.get("run", ""))
                if match and path.name not in OWN_VERSION:
                    variable = "UV_CONSTRAINT" if match.group(1) else "PIP_CONSTRAINT"
                    yield pytest.param(
                        path.name, variable, step, id=f"{path.name}::{key}"
                    )


INSTALL_STEPS = list(_install_steps())


def test_the_scan_finds_the_install_steps():
    # Arrange
    minimum = 11
    # Act
    found = len(INSTALL_STEPS)
    # Assert
    assert found >= minimum


@pytest.mark.parametrize("filename,variable,step", INSTALL_STEPS)
def test_an_install_step_uses_the_fixed_versions(filename, variable, step):
    # Arrange
    expected = UNLESS_NEWEST if filename in CALLED_DAILY else CONSTRAINTS
    # Act
    observed = (step.get("env") or {}).get(variable)
    # Assert
    assert observed == expected, (
        f"{filename}, step {step.get('name')!r}: set {variable}: {expected}, or a "
        "package release can turn every pull request red."
    )


def test_only_the_daily_run_asks_for_the_newest_packages():
    # Arrange
    callers = {}
    # Act
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        for job in _load(path.name)["jobs"].values():
            if "newest_packages" in (job.get("with") or {}):
                called = job["uses"].rsplit("/", 1)[-1]
                callers.setdefault(path.name, set()).add(called)
    # Assert
    assert callers == {"newest-packages.yml": CALLED_DAILY}


def test_the_daily_run_never_runs_on_a_pull_request_or_push():
    # Arrange
    allowed = {"schedule", "workflow_dispatch"}
    # Act
    triggers = set(_triggers("newest-packages.yml"))
    # Assert
    assert triggers == allowed


@pytest.mark.parametrize("name", sorted(CALLED_DAILY))
def test_a_called_workflow_installs_fixed_versions_by_default(name):
    # Arrange
    inputs = _triggers(name)["workflow_call"]["inputs"]
    # Act
    default = inputs["newest_packages"]["default"]
    # Assert
    assert default is False


@pytest.mark.parametrize("name", sorted(CALLED_DAILY))
def test_the_daily_run_does_not_wait_for_its_own_concurrency_group(name):
    """In a called workflow github.workflow is the caller's name."""
    # Arrange
    caller = _load("newest-packages.yml")["concurrency"]["group"]
    # Act
    called = _load(name)["concurrency"]["group"]
    # Assert
    assert called != caller


# EOF
