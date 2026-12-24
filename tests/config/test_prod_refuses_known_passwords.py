"""Production does not start with a default password."""

import os
import re
import subprocess
import sys

import pytest

from config.settings._known_passwords import KNOWN_SHA256, is_known
from tests.config.test_logging_wiring_per_environment import REPO_ROOT, REQUIRED_CONFIG

#: Put together here, so that the value is not one text.
KNOWN = "Password" + "123!"
CHOSEN = "test-only-never-connected-with"


@pytest.mark.parametrize("value", [KNOWN, KNOWN.upper(), f" {KNOWN}\n"])
def test_a_default_password_is_recognised_in_any_spelling(value):
    # Arrange
    # Act
    known = is_known(value)
    # Assert
    assert known


def test_a_chosen_password_is_not_known():
    # Arrange
    value = CHOSEN
    # Act
    known = is_known(value)
    # Assert
    assert not known


def test_the_list_holds_hashes_only():
    # Arrange
    entries = KNOWN_SHA256
    # Act
    others = [entry for entry in entries if not re.fullmatch(r"[0-9a-f]{64}", entry)]
    # Assert
    assert len(entries) >= 20 and others == []


def _start(tmp_path, **changes):
    env = {**os.environ, **REQUIRED_CONFIG["settings_prod"], **changes}
    env["SCITEX_HUB_LOG_DIR"] = str(tmp_path)
    env["PYTHONPATH"] = os.pathsep.join([str(REPO_ROOT), env.get("PYTHONPATH", "")])
    return subprocess.run(
        [sys.executable, "-c", "import config.settings.settings_prod"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "name", ["SCITEX_HUB_POSTGRES_PASSWORD", "SCITEX_HUB_DJANGO_SECRET_KEY"]
)
def test_production_refuses_a_default_value(tmp_path, name):
    # Arrange
    changes = {"SCITEX_HUB_DB_PASSWORD": "", name: KNOWN}
    # Act
    result = _start(tmp_path, **changes)
    # Assert
    assert (result.returncode != 0, "ImproperlyConfigured" in result.stderr) == (
        True,
        True,
    )


def test_the_refusal_does_not_repeat_the_value(tmp_path):
    # Arrange
    changes = {"SCITEX_HUB_DB_PASSWORD": "", "SCITEX_HUB_POSTGRES_PASSWORD": KNOWN}
    # Act
    result = _start(tmp_path, **changes)
    # Assert
    assert KNOWN not in result.stderr


def test_production_starts_with_a_chosen_password(tmp_path):
    # Arrange
    changes = {"SCITEX_HUB_DB_PASSWORD": ""}
    # Act
    result = _start(tmp_path, **changes)
    # Assert
    assert result.returncode == 0, result.stderr[-2000:]
