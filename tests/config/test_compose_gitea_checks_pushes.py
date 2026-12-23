#!/usr/bin/env python3
"""Development and production Gitea carry the check of pushes, switched off.

One variable, ``SCITEX_HUB_PUSH_CHECK_ENABLED``, switches it. The start script
(``common/gitea/start.sh``) reads it and points Git at the mounted hooks, so the
script, the hooks and the variable must all reach the container. What the hook
does is tested in ``tests/apps/gitea_app/test_push_check.py``.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
import yaml

from tests.config._compose_helpers import environment

DOCKER = Path(__file__).resolve().parents[2] / "deployment/docker"
COMPOSE = {
    "dev": DOCKER / "docker_dev/docker-compose.yml",
    "prod": DOCKER / "docker_prod/docker-compose.yml",
}
START = "/etc/scitex-gitea-start.sh"
#: Every server hook that Gitea keeps in a repository.
GITEA_HOOKS = ("pre-receive", "update", "post-receive", "proc-receive")


@pytest.fixture(params=sorted(COMPOSE))
def gitea(request):
    path = COMPOSE[request.param]
    service = yaml.safe_load(path.read_text())["services"]["gitea"]
    return {"folder": path.parent, **service}


def _mounted_at(service, target) -> Path:
    """The file or folder in this repository that is mounted at *target*."""
    for volume in service["volumes"]:
        source, where, *mode = volume.split(":")
        if where == target:
            assert mode == ["ro"], volume
            return (service["folder"] / source).resolve()
    raise AssertionError(f"nothing is mounted at {target}")


def test_the_check_is_off_unless_switched_on(gitea):
    # Arrange
    env = environment(gitea)
    # Act
    value = env.get("SCITEX_HUB_PUSH_CHECK_ENABLED")
    # Assert
    assert value == "${SCITEX_HUB_PUSH_CHECK_ENABLED:-false}"



def test_production_asks_the_hub_by_a_name_it_allows():
    # Arrange: the names that settings_prod.py adds to every deployment's own
    settings = (DOCKER.parents[1] / "config/settings/settings_prod.py").read_text()
    allowed = re.findall(r'^ALLOWED_HOSTS \+= \["([^"]+)"\]$', settings, re.MULTILINE)
    service = yaml.safe_load(COMPOSE["prod"].read_text())["services"]["gitea"]
    # Act
    url = environment(service)["SCITEX_HUB_PUSH_CHECK_URL"]
    # Assert
    assert url in {
        f"${{SCITEX_HUB_PUSH_CHECK_URL:-http://{name}:8000}}" for name in allowed
    }


def test_gitea_starts_through_the_script(gitea):
    # Arrange
    script = _mounted_at(gitea, START)
    # Act
    command = gitea["command"]
    # Assert
    assert (command, script.is_file()) == (["bash", START], True)


def test_the_images_own_entrypoint_stays(gitea):
    # Arrange
    # Act
    override = gitea.get("entrypoint")
    # Assert
    assert override is None


def test_the_hooks_are_where_the_script_points_git(gitea):
    # Arrange
    script = _mounted_at(gitea, START).read_text()
    # Act
    hooks = _mounted_at(gitea, re.search(r"^hooks=(\S+)$", script, re.M)[1])
    # Assert
    assert [n for n in GITEA_HOOKS if not os.access(hooks / n, os.X_OK)] == []


def test_gitea_itself_does_not_keep_the_setting(gitea):
    # Arrange: a GITEA__... variable would stay in app.ini after the switch
    env = environment(gitea)
    # Act
    named = [name for name in env if "hookspath" in name.lower()]
    # Assert
    assert named == []


def test_the_example_environment_names_the_switch():
    # Arrange
    text = (DOCKER / "envs/.env.example").read_text()
    # Act
    lines = text.splitlines()
    # Assert
    assert "SCITEX_HUB_PUSH_CHECK_ENABLED=false" in lines
