"""The pane's tool client keeps compiled Python off the Workspace's small tmpfs,
and a full one is reported as such (dev, 2026-12-22: ``[Errno 28] No space
left on device`` told the user nothing).
"""

import os
import subprocess
import sys

from apps.infra.llm_app.assistant import container_client as cc

FULL = "OSError: [Errno 28] No space left on device"


def _compiled_by_the_client(prefix) -> list:
    subprocess.run(
        [sys.executable, "-I", "-c", cc.CLIENT_SOURCE, "usage"],
        env={**os.environ, "PYTHONPYCACHEPREFIX": str(prefix)},
        capture_output=True,
        timeout=60,
    )
    return list(prefix.rglob("*.pyc"))


def test_the_client_writes_compiled_files_under_the_prefix(tmp_path):
    # Arrange: ``-I`` makes Python itself ignore the variable.
    prefix = tmp_path / "pycache"
    # Act
    compiled = _compiled_by_the_client(prefix)
    # Assert
    assert compiled


def test_a_tool_error_of_a_full_disk_names_the_temporary_space():
    # Arrange
    content = [f"{FULL}: '/tmp/fig.png'"]
    # Act
    error = cc.first_text(content)
    # Assert
    assert error.startswith("The SciTeX Workspace is out of temporary space.")


def test_a_client_that_dies_on_a_full_disk_names_the_temporary_space():
    # Arrange
    result = {"stdout": FULL, "returncode": 1}
    # Act
    _payload, error = cc.parse_output(result)
    # Assert
    assert error.startswith("The SciTeX Workspace is out of temporary space.")


def test_the_original_error_is_kept():
    # Arrange
    content = [f"{FULL}: '/tmp/fig.png'"]
    # Act
    error = cc.first_text(content)
    # Assert
    assert content[0] in error


def test_a_full_home_is_not_called_temporary_space():
    # Arrange
    content = [f"{FULL}: '/home/alice/proj/lab/fig.png'"]
    # Act
    error = cc.first_text(content)
    # Assert
    assert error == content[0]


# EOF
