#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/deployment/test_scitex_dependencies_are_minimum_only.py
"""SciTeX dependencies in pyproject.toml are minimum-only (``>=X``).

Operator decision 2026-12-16: package metadata declares floors only, never an
upper bound (``<0.5.27``) or an exact pin (``==``) on a SciTeX package. Exact
pins live ONLY in the production image (deployment/docker/docker_prod/
Dockerfile.prod), which is what keeps a release reproducible; the floors there
are checked against these declarations by test_dockerfile_pins_satisfy_declared_floors.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from packaging.requirements import Requirement

REPO_ROOT = Path(__file__).resolve().parents[2]
PYPROJECT = REPO_ROOT / "pyproject.toml"
_SCITEX_FAMILY = ("scitex", "figrecipe", "crossref-local", "openalex-local", "socialia")


def _is_scitex_family(name: str) -> bool:
    canonical = name.lower().replace("_", "-")
    return any(canonical == p or canonical.startswith(p + "-") for p in _SCITEX_FAMILY)


def _scitex_requirements() -> list[Requirement]:
    project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
    groups = [project.get("dependencies", [])]
    groups += list(project.get("optional-dependencies", {}).values())
    return [
        req
        for group in groups
        for req in map(Requirement, group)
        if _is_scitex_family(req.name)
    ]


def _non_minimum(requirement: Requirement) -> list[str]:
    return [str(spec) for spec in requirement.specifier if spec.operator != ">="]


def test_scitex_requirements_are_found():
    """Control: the parser sees the SciTeX dependencies, so the guard can fail."""
    # Arrange
    minimum_expected = 10
    # Act
    found = len(_scitex_requirements())
    # Assert
    assert found >= minimum_expected


def test_scitex_dependencies_declare_floors_only():
    # Arrange
    expected = []
    # Act
    offenders = [
        f"{req}: {', '.join(_non_minimum(req))}"
        for req in _scitex_requirements()
        if _non_minimum(req)
    ]
    # Assert
    assert offenders == expected, (
        "SciTeX dependencies are minimum-only (>=X); exact pins belong in "
        "Dockerfile.prod only"
    )
