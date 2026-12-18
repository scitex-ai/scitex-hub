#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""No root process may create the app user's shared runtime log.

WHY THIS TEST EXISTS. Prod release 14 attempt 1 (2026-12-17) crash-looped
django for 5.5 minutes: ``scitex_logging`` opens
``$SCITEX_DIR/logging/runtime/scitex-YYYY-MM-DD.log`` at import, a ROOT process
in the django container (a bare ``docker exec <django> python manage.py ...``;
the container's default user is root) had created that day's file
``root:root 0644``, and django (uid 1000) then died at import with
PermissionError. ``config/app_user.py`` re-runs such a root process as the
owner of ``$SCITEX_DIR`` before anything imports ``scitex_logging``.

These tests pin: the decision (who must become whom), that the re-executed
command is the same command, that the guard runs before every other hub
import, that it watches the same directory ``scitex_logging`` writes into, and
that the prod container really has that directory owned by the app user with
``gosu`` available to drop to it.

THE LIMIT. The tests do not run as root, so the actual ``gosu`` re-exec is not
executed here; its argv is built by the same function the guard calls.
"""

from __future__ import annotations

import ast
import os
import pwd
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from config.app_user import app_user_owning, gosu_argv

REPO = Path(__file__).resolve().parents[2]
CONFIG_INIT = REPO / "config" / "__init__.py"
PROD = REPO / "deployment" / "docker" / "docker_prod"
COMPOSE = PROD / "docker-compose.yml"
DOCKERFILE = PROD / "Dockerfile.prod"
ROOT_INIT = REPO / "deployment" / "docker" / "common" / "scripts" / "root-init.sh"

not_root = pytest.mark.skipif(os.geteuid() == 0, reason="needs a non-root owner")


@not_root
def test_root_over_an_app_owned_scitex_dir_becomes_its_owner(tmp_path):
    # Arrange
    me = pwd.getpwuid(os.getuid()).pw_name
    # Act
    user = app_user_owning(tmp_path, euid=0)
    # Assert
    assert user == me


def test_a_non_root_process_is_left_alone(tmp_path):
    # Arrange
    euid = os.getuid() or 1000
    # Act
    user = app_user_owning(tmp_path, euid=euid)
    # Assert
    assert user is None


def test_root_over_a_root_owned_scitex_dir_is_left_alone():
    # Arrange: dev container / CI: everything is root, nothing is shared.
    root_owned = Path("/")
    # Act
    user = app_user_owning(root_owned, euid=0)
    # Assert
    assert user is None


def test_root_without_a_scitex_dir_is_left_alone(tmp_path):
    # Arrange
    absent = tmp_path / "absent"
    # Act
    user = app_user_owning(absent, euid=0)
    # Assert
    assert user is None


def test_reexec_runs_the_identical_command_as_the_owner():
    # Arrange: `python -I -c CODE` must come back as exactly that command.
    orig = ["python", "-I", "-c", "print('x')", "arg"]
    # Act
    argv = gosu_argv("scitex", orig, "/usr/local/bin/python3.12")
    # Assert
    assert argv == [
        "gosu",
        "scitex",
        "/usr/local/bin/python3.12",
        "-I",
        "-c",
        "print('x')",
        "arg",
    ]


def test_guard_runs_before_any_other_hub_import():
    # Arrange
    body = ast.parse(CONFIG_INIT.read_text(encoding="utf-8")).body
    stdlib_only = {"os", "json", "logging"}
    # Act: index of the guard call, and of the first non-stdlib statement.
    call = next(
        i
        for i, node in enumerate(body)
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and getattr(node.value.func, "id", None) == "run_as_app_user"
    )
    first_other = next(
        i
        for i, node in enumerate(body)
        if not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))
        and not (
            isinstance(node, ast.Import) and {a.name for a in node.names} <= stdlib_only
        )
        and not (isinstance(node, ast.ImportFrom) and node.module == "app_user")
    )
    # Assert
    assert call == first_other


def test_guard_watches_the_directory_scitex_logging_writes_into(tmp_path):
    # Arrange: a fresh interpreter, so scitex_logging configures at import.
    scitex_dir = tmp_path / "scitex"
    code = "import scitex_logging; print(scitex_logging.get_log_path())"
    env = {**os.environ, "SCITEX_DIR": str(scitex_dir)}
    # Act
    out = (
        subprocess.run(
            [sys.executable, "-c", code],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
        .stdout.strip()
        .splitlines()[-1]
    )
    # Assert
    assert Path(out).parent == scitex_dir / "logging" / "runtime"


def test_prod_django_shared_state_belongs_to_the_app_user_and_gosu_exists():
    # Arrange
    django = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]["django"]
    env = dict(item.split("=", 1) for item in django["environment"])
    # Act
    mounts = {str(v).split(":")[1] for v in django["volumes"] if ":" in str(v)}
    root_init = ROOT_INIT.read_text(encoding="utf-8")
    dockerfile = DOCKERFILE.read_text(encoding="utf-8")
    # Assert: SCITEX_DIR is the shared volume, root-init makes it the app
    # user's, and the image carries gosu to drop to that user.
    assert (
        env["SCITEX_DIR"] in mounts,
        " .scitex " in root_init.replace("\\\n", " "),
        'prepare_bootstrap_directories /app "$(id -u scitex)"' in root_init,
        "    gosu \\" in dockerfile,
    ) == (True, True, True, True)
