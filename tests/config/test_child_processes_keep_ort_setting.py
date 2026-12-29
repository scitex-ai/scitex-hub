"""Programs started by the Hub see ORT_DISABLE_TELEMETRY as the image sets it."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from apps.infra.project_app.services.first_project_samples import _run_env
from apps.workspace.console_app.services.user_process_env import user_process_env
from apps.workspace.console_app.workspace_api.execution import _program_env
from scitex_hub.project._mcp.handlers import _code_env

NAME = "ORT_DISABLE_TELEMETRY"
DEPLOYMENT = Path(__file__).resolve().parents[2] / "deployment"


@pytest.fixture
def image_setting():
    """The variable in this process, as the image sets it."""
    saved = os.environ.get(NAME)
    os.environ[NAME] = "1"
    yield "1"
    if saved is None:
        del os.environ[NAME]
    else:
        os.environ[NAME] = saved


@pytest.mark.parametrize(
    "build",
    [
        user_process_env,
        _run_env,
        _code_env,
        lambda: _program_env("alice", "/tmp", 1, "/tmp"),
    ],
    ids=["user_process", "first_project_run", "mcp_code", "workspace_program"],
)
def test_a_child_process_sees_the_setting(image_setting, build):
    # Arrange
    code = f"import os; print(os.environ.get({NAME!r}))"
    # Act
    child = subprocess.run(
        [sys.executable, "-c", code],
        env=build(), capture_output=True, text=True, check=True,
    )
    # Assert
    assert child.stdout.strip() == image_setting


@pytest.mark.parametrize(
    "definition",
    [
        "singularity/scitex-base.def",
        "singularity/scitex-hub-shared-v0.1.0.def",
        "host-setup/jupyter-helper/sif/jupyter.def",
    ],
)
def test_the_definition_sets_it_at_run_time(definition):
    # Arrange
    text = (DEPLOYMENT / definition).read_text(encoding="utf-8")
    # Act
    environment = text.split("\n%environment\n")[1].split("\n%")[0]
    # Assert
    assert f"export {NAME}=1" in environment


@pytest.mark.parametrize("stack", ["docker_dev", "docker_prod"])
@pytest.mark.parametrize(
    "service",
    ["writer_compile_public", "writer_compile_member"]
    + [f"writer_slot_{n}" for n in (1, 2, 3, 4)],
)
def test_the_writer_service_sets_it(stack, service):
    # Arrange
    path = DEPLOYMENT / "docker" / stack / "docker-compose.yml"
    # Act
    services = yaml.safe_load(path.read_text(encoding="utf-8"))["services"]
    # Assert
    assert f"{NAME}=1" in services[service]["environment"]
