"""The remote directory check asks about exactly the directory it was given."""

import subprocess

import pytest

from apps.infra.project_app.ssh_safety import remote_directory_check

pytestmark = pytest.mark.security

NAMES = [
    "plain",
    "two words",
    "it's",
    'a"b',
    "$(touch made)",
    "`touch made`",
    "a; touch made",
]


def _answer(path, cwd):
    result = subprocess.run(
        ["sh", "-c", remote_directory_check(str(path))],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=10,
    )
    return result.stdout.strip()


@pytest.mark.parametrize("name", NAMES)
def test_an_existing_directory_is_found(tmp_path, name):
    # Arrange
    (tmp_path / name).mkdir()
    # Act
    answer = _answer(tmp_path / name, tmp_path)
    # Assert
    assert (answer, (tmp_path / "made").exists()) == ("OK", False)


@pytest.mark.parametrize("name", NAMES)
def test_a_missing_directory_is_not_found(tmp_path, name):
    # Arrange
    missing = tmp_path / name
    # Act
    answer = _answer(missing, tmp_path)
    # Assert
    assert (answer, (tmp_path / "made").exists()) == ("NOT_FOUND", False)
