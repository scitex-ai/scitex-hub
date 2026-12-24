"""The forward to our own model: only that, only for the Hub's containers."""

from pathlib import Path

import pytest
import yaml

COMPOSE = (
    Path(__file__).parents[2] / "deployment/docker/docker_prod/docker-compose.yml"
)


@pytest.fixture(scope="module")
def services():
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]


def test_it_runs_only_when_asked_for(services):
    # Arrange
    service = services["model_path"]
    # Act
    profiles = service["profiles"]
    # Assert
    assert profiles == ["model-path"]


def test_it_publishes_no_port(services):
    # Arrange
    service = services["model_path"]
    # Act
    published = service.get("ports"), service.get("network_mode")
    # Assert
    assert published == (None, None)


@pytest.mark.parametrize(
    "option",
    [
        "-NT",
        "-F/dev/null",
        "-oBatchMode=yes",
        "-oIdentitiesOnly=yes",
        "-oStrictHostKeyChecking=yes",
        "-oExitOnForwardFailure=yes",
        "-oServerAliveInterval=15",
    ],
)
def test_the_connection_is_only_a_forward_that_ends_when_dead(services, option):
    # Arrange
    service = services["model_path"]
    # Act
    command = service["command"]
    # Assert
    assert option in command


def test_it_starts_again_by_itself(services):
    # Arrange
    service = services["model_path"]
    # Act
    restart = service["restart"]
    # Assert
    assert restart == "always"


@pytest.mark.parametrize("name", ["django", "celery_worker"])
def test_the_models_key_comes_as_a_file(services, name):
    # Arrange
    expected = (
        "${SCITEX_HUB_MODEL_KEY_HOST_FILE:-/dev/null}"
        ":/run/secrets/scitex-hub-model-key:ro"
    )
    # Act
    volumes = services[name]["volumes"]
    # Assert
    assert expected in volumes
