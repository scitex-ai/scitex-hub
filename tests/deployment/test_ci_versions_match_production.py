#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/deployment/test_ci_versions_match_production.py
"""CI tests with the versions production ships.

Pull requests install the versions in .github/ci/constraints.txt; the
production image installs the exact pins of Dockerfile.prod. A package that
differs between the two is tested in one version and shipped in another. The
exceptions, each with its reason, are NOT_FOLLOWED in raise_constraints.py.
"""

from __future__ import annotations

import importlib.util
import re
import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".github/ci/raise_constraints.py"
FIX = "Run `make ci-versions` and commit .github/ci/constraints.txt."

_spec = importlib.util.spec_from_file_location("raise_constraints", SCRIPT)
RAISE = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(RAISE)


def _ci_versions(python: str) -> dict[str, str]:
    environment = {"python_version": python, "python_full_version": f"{python}.99"}
    lines = RAISE.CONSTRAINTS.read_text(encoding="utf-8").splitlines()
    requirements = [Requirement(ln) for ln in lines if ln and not ln.startswith("#")]
    return {
        canonicalize_name(req.name): next(iter(req.specifier)).version
        for req in requirements
        if req.marker is None or req.marker.evaluate(environment)
    }


def _declared() -> list[Requirement]:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    extras = project["optional-dependencies"]
    return [
        Requirement(raw)
        for raw in project["dependencies"] + extras["all"] + extras["dev"]
    ]


def test_production_pins_are_the_versions_ci_tests_with():
    # Arrange
    tested = _ci_versions(RAISE.production_python())
    shipped = RAISE.exact_pins(RAISE.DOCKERFILE)
    # Act
    different = {
        name: f"production ships {version}, CI tests {tested.get(name)}"
        for name, version in shipped.items()
        if name not in RAISE.NOT_FOLLOWED and tested.get(name) != version
    }
    # Assert
    assert different == {}, FIX


def test_the_pin_reader_finds_the_production_pins():
    # Arrange
    expected = {"scitex-writer", "scitex-clew", "figrecipe", "django"}
    # Act
    found = set(RAISE.exact_pins(RAISE.DOCKERFILE))
    # Assert
    assert expected <= found


@pytest.mark.parametrize("name", sorted(RAISE.NOT_FOLLOWED))
def test_an_exception_is_still_replaced_by_a_later_upgrade_layer(name):
    """The reason must stay true: pinned first, then named without a version."""
    # Arrange
    dockerfile = re.sub(
        r"^\s*#.*\n", "", RAISE.DOCKERFILE.read_text(encoding="utf-8"), flags=re.M
    )
    installs = re.findall(r"^RUN (?:[^\n]*\\\n)*[^\n]*", dockerfile, re.M)
    upgrades = "\n".join(run for run in installs if "--upgrade" in run)
    # Act
    observed = (
        name in RAISE.exact_pins(RAISE.DOCKERFILE),
        re.search(rf'"{name}(>=[^"]*)?"', upgrades) is not None,
    )
    # Assert
    assert observed == (True, True), (
        f"{name} no longer floats in the production image: remove it from "
        f"NOT_FOLLOWED in {SCRIPT.name}. {FIX}"
    )


def test_ci_uses_the_reviewed_version_of_the_audit():
    # Arrange
    reviewed = RAISE.exact_pins(RAISE.AUDIT_WORKFLOW)
    # Act
    tested = {name: _ci_versions("3.12").get(name) for name in reviewed}
    # Assert
    assert reviewed.keys() == {"scitex-dev"} and tested == reviewed, FIX


@pytest.mark.parametrize("python", ["3.11", "3.12", "3.13"])
def test_every_declared_dependency_has_a_ci_version_that_satisfies_it(python):
    # Arrange
    tested = _ci_versions(python)
    # Act
    unsatisfied = {
        str(req): tested.get(canonicalize_name(req.name))
        for req in _declared()
        if not req.specifier.contains(
            tested.get(canonicalize_name(req.name), "0"), prereleases=True
        )
        or canonicalize_name(req.name) not in tested
    }
    # Assert
    assert unsatisfied == {}, FIX


# EOF
