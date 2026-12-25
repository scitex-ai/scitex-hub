"""JupyterLab deployment wiring (re-review N4, I6, publicsuffixlist pin).

* N4: with the jupyter override, ``django`` (revocation hooks) and
  ``celery_worker`` (beat retry of unconfirmed cancels) reach the root helper's
  socket, and both images' start scripts put ``scitex`` in the helper's group
  before dropping privileges. Without that every revocation stays ``stopping``
  while the job keeps running.
* I6: the gateway gets its own minimal env file, never ``.env.prod``.
* The hub origin is documented, and the Public Suffix List is pinned.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
PROD = REPO / "deployment" / "docker" / "docker_prod"
ENVS = REPO / "deployment" / "docker" / "envs"
HELPER_DIR = "/run/scitex-jupyter-helper"
HELPER_SOCKET = f"{HELPER_DIR}/helper.sock"


@pytest.fixture(name="base", scope="module")
def _base() -> dict:
    return yaml.safe_load((PROD / "docker-compose.yml").read_text(encoding="utf-8"))[
        "services"
    ]


@pytest.fixture(name="override", scope="module")
def _override() -> dict:
    path = PROD / "docker-compose.jupyter.yml"
    return (
        yaml.safe_load(path.read_text(encoding="utf-8"))["services"]
        if path.exists()
        else {}
    )


def _env(service: dict) -> dict:
    env = service.get("environment") or []
    return dict(e.split("=", 1) for e in env) if isinstance(env, list) else dict(env)


@pytest.mark.parametrize("name", ["django", "celery_worker"])
def test_n4_the_override_mounts_the_helper_socket_dir(override, name):
    # Arrange
    volumes = (override.get(name) or {}).get("volumes") or []
    # Act
    targets = {v.split(":")[1] for v in volumes}
    # Assert
    assert HELPER_DIR in targets


@pytest.mark.parametrize("name", ["django", "celery_worker"])
def test_n4_the_override_points_the_hub_at_the_mounted_socket(override, name):
    # Arrange
    service = override.get(name) or {}
    # Act
    socket_path = _env(service).get("SCITEX_HUB_JUPYTER_HELPER_SOCKET")
    # Assert
    assert socket_path == HELPER_SOCKET


@pytest.mark.parametrize("name", ["django", "celery_worker"])
def test_n4_the_override_passes_the_helper_group(override, name):
    # Arrange
    service = override.get(name) or {}
    # Act
    gid = _env(service).get("SCITEX_HUB_JUPYTER_HELPER_GID", "")
    # Assert
    assert gid.startswith("${SCITEX_HUB_JUPYTER_HELPER_GID:?")


@pytest.mark.parametrize(
    "script",
    [PROD / "root-init.sh", REPO / "deployment/docker/common/scripts/image-runtime.sh"],
)
def test_n4_start_scripts_join_the_helper_group_before_dropping_privileges(script):
    # Arrange
    text = script.read_text(encoding="utf-8")
    # Act
    joins = text.find('usermod -aG "$(getent group "$SCITEX_HUB_JUPYTER_HELPER_GID"')
    drops = text.rfind('exec gosu scitex "$@"')
    # Assert
    assert 0 <= joins < drops


def test_n4_the_override_is_wired_into_make_and_compose_env():
    # Arrange
    sources = [
        (REPO / "Makefile").read_text(),
        (REPO / "scripts/deploy/compose_env.sh").read_text(),
    ]
    # Act
    wired = ["-f docker-compose.jupyter.yml --profile jupyter" in s for s in sources]
    # Assert
    assert wired == [True, True]


def test_n4_the_hub_origin_is_documented():
    # Arrange
    text = (ENVS / ".env.example").read_text(encoding="utf-8")
    # Act
    documented = "SCITEX_HUB_JUPYTER_HUB_ORIGIN" in text
    # Assert
    assert documented


def test_i6_the_gateway_does_not_load_the_hubs_env_file(base):
    # Arrange
    env_files = base["jupyter_gateway"].get("env_file") or []
    # Act
    names = [Path(f).name for f in env_files]
    # Assert
    assert names == [".env.jupyter-gateway"]


def test_i6_the_gateway_env_template_holds_only_gateway_keys():
    # Arrange
    allowed = {
        "SCITEX_HUB_DJANGO_SECRET_KEY", "SCITEX_HUB_GITEA_SSH_PORT", "SCITEX_HUB_GITEA_TOKEN",
        "SCITEX_HUB_POSTGRES_DB", "SCITEX_HUB_POSTGRES_USER", "SCITEX_HUB_POSTGRES_PASSWORD",
    }  # fmt: skip
    text = (ENVS / ".env.jupyter-gateway.example").read_text(encoding="utf-8")
    # Act
    keys = set(re.findall(r"^#? ?([A-Z][A-Z0-9_]+)=", text, flags=re.M))
    extra = {k for k in keys - allowed if not k.startswith("SCITEX_HUB_JUPYTER_")}
    # Assert
    assert extra == set()


def test_the_gateway_mounts_only_the_session_sockets(base):
    # Arrange
    volumes = base["jupyter_gateway"].get("volumes") or []
    # Act
    # Assert
    assert volumes == [
        "/var/lib/scitex-jupyter/sessions:/var/lib/scitex-jupyter/sessions:ro"
    ]


def test_publicsuffixlist_has_a_dated_floor_and_an_upper_bound():
    # Arrange: package metadata takes ranges, never == (scitex-dev PS-237); the
    # floor fixes the oldest list data the guard may run with.
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    # Act
    specs = re.findall(r'"publicsuffixlist([^"]*)"', text)
    # Assert
    assert specs and all(re.fullmatch(r">=1\.1\.2\.2026\d{4},<1\.2", s) for s in specs)
