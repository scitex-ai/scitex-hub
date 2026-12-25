#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/config/test_prod_runtime_ci_leg.py
"""CI runs the mail tests on the interpreter production runs.

Pull requests into develop run the full suite on Python 3.12 only, which
resolves the newest Django; production on Python 3.11 resolved Django 5.2.x
from the same pyproject. A notice broadcast written against the Django 6 mail
API passed CI and failed for every production recipient (2026-12-16). The
``prod-runtime-mail`` leg closes that gap: it reads the production interpreter
and the exact Django pin from Dockerfile.prod at run time. These tests run the
leg's own extraction against the Dockerfile and keep the selection on
django.core.mail.
"""

from __future__ import annotations

import re
import subprocess
import tomllib
from pathlib import Path

import yaml
from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/pytest-matrix-on-ubuntu-py3-11-3-12-3-13.yml"
DOCKERFILE = ROOT / "deployment/docker/docker_prod/Dockerfile.prod"


def _job() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]["prod-runtime-mail"]


def _run(step_name: str) -> str:
    return next(s for s in _job()["steps"] if s.get("name") == step_name)["run"]


def _production_python() -> str:
    match = re.search(
        r"^FROM python:(\d+\.\d+)\S* AS runtime$", DOCKERFILE.read_text(), re.M
    )
    assert match, "Dockerfile.prod has no `FROM python:X.Y... AS runtime` stage"
    return match.group(1)


def _selection() -> re.Pattern:
    match = re.search(
        r"grep -rlE --include='test_\*\.py' \\\s+'([^']+)' tests",
        _run("Run the mail tests"),
    )
    assert match, "the mail-test selection command is missing"
    return re.compile(match.group(1))


def _production_django() -> str:
    pins = re.findall(
        r'^\s*"Django==([0-9][0-9a-z.]*)" \\$', DOCKERFILE.read_text(), re.M
    )
    assert len(pins) == 1, f"Dockerfile.prod must pin Django exactly once: {pins}"
    return pins[0]


def _leg_extracts(variable: str) -> str:
    """Run the leg's own `variable=$(sed ...)` line against Dockerfile.prod."""
    install = _run("Install dependencies (production Python)")
    prefix = f"{variable}=$("
    line = next(
        line.strip() for line in install.splitlines() if line.strip().startswith(prefix)
    )
    command = line[len(prefix) : -1]
    assert command.startswith("sed -nE ") and command.endswith(' "$dockerfile"')
    return subprocess.run(
        ["bash", "-c", command.replace('"$dockerfile"', '"$1"'), "_", str(DOCKERFILE)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def test_leg_reads_the_production_python_from_the_dockerfile() -> None:
    # Arrange
    install = _run("Install dependencies (production Python)")
    # Act
    observed = (
        _leg_extracts("prod_python"),
        'test -n "$prod_python"' in install,
        'uv venv --seed --managed-python --python "$prod_python" .venv' in install,
    )
    # Assert
    assert observed == (_production_python(), True, True)


def test_leg_installs_the_declared_dependencies_and_the_production_django() -> None:
    # Arrange
    install = _run("Install dependencies (production Python)")
    # Act
    observed = (
        _leg_extracts("prod_django"),
        'test -n "$prod_django"' in install,
        'uv pip install --python .venv/bin/python -e ".[all,dev]" "Django==$prod_django"'
        in install,
        "||" in install,
    )
    # Assert
    assert observed == (_production_django(), True, True, False)


def test_production_django_pin_satisfies_the_pyproject_floor() -> None:
    # Arrange
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    dependencies = list(project.get("dependencies", []))
    for extra in project.get("optional-dependencies", {}).values():
        dependencies += extra
    # Act
    satisfied = {
        Requirement(dep).specifier.contains(_production_django())
        for dep in dependencies
        if Requirement(dep).name.lower() == "django"
    }
    # Assert
    assert satisfied == {True}


def test_every_stage_and_the_site_packages_copy_use_the_runtime_python() -> None:
    # Arrange
    text = DOCKERFILE.read_text()
    # Act
    copied = re.findall(
        r"^COPY --from=python-builder /usr/local/lib/python(\d+\.\d+)/site-packages "
        r"/usr/local/lib/python(\d+\.\d+)/site-packages$",
        text,
        re.M,
    )
    bases = set(re.findall(r"^FROM python:(\d+\.\d+)\S* AS ", text, re.M))
    # Assert
    py = _production_python()
    assert (copied, bases) == ([(py, py)], {py})


def test_leg_runs_on_every_pull_request() -> None:
    # Arrange
    job = _job()
    # Act
    condition = job.get("if")
    # Assert
    assert condition is None


def test_selection_covers_the_notice_and_mail_delivery_tests() -> None:
    # Arrange
    pattern = _selection()
    expected = [
        "tests/apps/auth_app/test_user_notices.py",
        "tests/apps/auth_app/test_mail_delivery_record.py",
        "tests/config/test_email_date_header.py",
    ]
    # Act
    selected = [path for path in expected if pattern.search((ROOT / path).read_text())]
    # Assert
    assert selected == expected


def test_selection_skips_tests_that_do_not_touch_mail() -> None:
    # Arrange
    pattern = _selection()
    # Act
    matched = bool(
        pattern.search(Path(__file__).with_name("test_api_surface.py").read_text())
    )
    # Assert
    assert matched is False


# EOF
