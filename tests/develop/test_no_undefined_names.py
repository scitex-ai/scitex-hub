"""No module in ``apps`` or ``config`` uses a name it never defined.

Such a line raises NameError the first time it runs. Ruff finds it without
running anything (rule F821). ``--ignore-noqa``: a comment does not define the
name, so it does not count as a repair.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _undefined_names(*paths) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--no-cache", "--ignore-noqa"]
        + ["--select", "F821", "--output-format", "concise", *map(str, paths)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.guards(defect="a module uses a name that is not imported or defined")
def test_apps_and_config_use_no_undefined_name():
    # Arrange
    folders = ("apps", "config")
    # Act
    result = _undefined_names(*folders)
    # Assert
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_check_reports_an_undefined_name(tmp_path):
    # Arrange
    module = tmp_path / "module.py"
    module.write_text("print(never_defined)  # noqa: F821\n")
    # Act
    result = _undefined_names(module)
    # Assert
    assert "F821" in result.stdout, result.stdout + result.stderr
