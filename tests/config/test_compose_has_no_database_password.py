"""No Compose file brings a database password of its own.

A password in a public file is everybody's password. A missing one must stop
the start and say what to set.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

DOCKER = Path(__file__).resolve().parents[2] / "deployment/docker"
BASE = DOCKER / "docker-compose.yml"
SHARED = (BASE, DOCKER / "docker_prod/docker-compose.yml")


@pytest.mark.parametrize("compose", SHARED, ids=lambda path: path.parent.name)
def test_every_use_of_the_database_password_requires_it(compose):
    # Arrange
    text = compose.read_text(encoding="utf-8")
    # Act
    uses = re.findall(r"\$\{SCITEX_HUB_POSTGRES_PASSWORD(..)", text)
    # Assert
    assert uses and set(uses) == {":?"}


def _start(tmp_path, *environment):
    if not shutil.which("docker"):
        pytest.skip("Docker is not installed")
    (tmp_path / "envs").mkdir()
    (tmp_path / "envs/.env.dev").touch()
    (tmp_path / "docker-compose.yml").write_text(BASE.read_text(encoding="utf-8"))
    settings = tmp_path / "settings"
    settings.write_text("\n".join(environment))
    command = ["docker", "compose", "--env-file", str(settings)]
    # "config" reads and checks the file and starts nothing.
    return subprocess.run(
        [*command, "-f", str(tmp_path / "docker-compose.yml"), "config", "--quiet"],
        env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


SECRETS = ("SCITEX_HUB_UMAMI_APP_SECRET=x",)


def test_a_start_without_a_password_says_what_to_set(tmp_path):
    # Arrange
    environment = SECRETS
    # Act
    result = _start(tmp_path, *environment)
    # Assert
    assert "no database password is set" in result.stderr


def test_a_set_password_is_enough(tmp_path):
    # Arrange
    environment = (*SECRETS, "SCITEX_HUB_POSTGRES_PASSWORD=chosen-here")
    # Act
    result = _start(tmp_path, *environment)
    # Assert
    assert result.returncode == 0, result.stderr
