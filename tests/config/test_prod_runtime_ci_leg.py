#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/config/test_prod_runtime_ci_leg.py
"""CI runs the mail tests on the interpreter production runs.

Pull requests into develop run the full suite on Python 3.12 only, which
resolves Django 6.x; production's Python 3.11 resolves Django 5.2.x from the
same pyproject. A notice broadcast written against the Django 6 mail API
passed CI and failed for every production recipient (2026-12-16). The
``prod-runtime-mail`` leg closes that gap; these tests keep it pointed at the
production interpreter and at the tests that exercise django.core.mail.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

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
    match = re.search(r"grep -rlE --include='test_\*\.py' \\\s+'([^']+)' tests", _run("Run the mail tests"))
    assert match, "the mail-test selection command is missing"
    return re.compile(match.group(1))


def test_leg_uses_the_production_python() -> None:
    # Arrange
    install = _run("Install dependencies (production Python)")
    # Act
    venv = next(
        line.strip()
        for line in install.splitlines()
        if line.strip().startswith("uv venv ")
    )
    # Assert
    assert venv == (
        f"uv venv --seed --managed-python --python {_production_python()} .venv"
    )


def test_leg_installs_the_declared_dependencies_unreduced() -> None:
    # Arrange
    install = _run("Install dependencies (production Python)")
    # Act
    observed = (
        'uv pip install --python .venv/bin/python -e ".[all,dev]"' in install,
        "||" in install,
    )
    # Assert
    assert observed == (True, False)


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
