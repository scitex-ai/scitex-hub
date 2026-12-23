"""The Hub's containers report no usage to others and clean up finished processes."""

from pathlib import Path

import pytest
import yaml

DOCKER = Path(__file__).resolve().parents[2] / "deployment/docker"
SERVICES = ("django", "celery_worker", "celery_beat")


def _dev(service):
    text = (DOCKER / "docker_dev/docker-compose.yml").read_text(encoding="utf-8")
    return yaml.safe_load(text)["services"][service]


@pytest.mark.parametrize(
    "dockerfile",
    ["Dockerfile", "docker_dev/Dockerfile", "docker_prod/Dockerfile.prod"],
)
def test_the_image_switches_onnxruntime_telemetry_off(dockerfile):
    # Arrange
    text = (DOCKER / dockerfile).read_text(encoding="utf-8")
    # Act
    final_stage = text[text.rindex("\nFROM ") :]
    # Assert
    assert "ORT_DISABLE_TELEMETRY=1" in final_stage


@pytest.mark.parametrize("service", SERVICES)
def test_dev_switches_it_off_without_a_new_image(service):
    # Arrange
    settings = _dev(service)
    # Act
    environment = settings["environment"]
    # Assert
    assert "ORT_DISABLE_TELEMETRY=1" in environment


@pytest.mark.parametrize("service", SERVICES)
def test_dev_runs_an_init_as_process_one(service):
    # Arrange
    settings = _dev(service)
    # Act
    init = settings.get("init")
    # Assert
    assert init is True


@pytest.mark.parametrize(
    "setup", ["docker-compose.override.yml", "docker_dev/docker-compose.yml"]
)
def test_nobody_signs_up_on_the_development_git_server(setup):
    # Arrange
    text = (DOCKER / setup).read_text(encoding="utf-8")
    # Act
    line = next(x for x in text.splitlines() if "DISABLE_REGISTRATION" in x)
    # Assert
    assert "true" in line
