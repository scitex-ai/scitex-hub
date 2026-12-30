"""The AI pane's warnings reach the container log in every deployed environment.

Dev, 2026-12-22: Groq refused every figure turn (413/400), and
``transport._provider_error`` logged each refusal at WARNING, but the only
logger above it was root, whose handlers start at ERROR (errors.log and the
error store), so the refusals reached no stream at all. The probe configures
logging exactly as Django does for one environment (``dictConfig`` of its
composed ``LOGGING``), emits a warning from the transport's logger, and reads
the process's own stderr: what a container log carries.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile

import pytest

from tests.config.test_logging_wiring_per_environment import (
    DEPLOYED_ENVIRONMENTS,
    REPO_ROOT,
    REQUIRED_CONFIG,
)

MARK = "llm-app-warning-probe-7f3c"

_PROBE = """
import logging, logging.config, os, sys
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings." + sys.argv[1]
import importlib
module = importlib.import_module("config.settings." + sys.argv[1])
logging.config.dictConfig(module.LOGGING)
logging.getLogger("apps.infra.llm_app.assistant.transport").warning(sys.argv[2])
"""


def _stderr_of(settings_module: str) -> str:
    environment = dict(os.environ)
    environment.update(REQUIRED_CONFIG[settings_module])
    environment["SCITEX_HUB_LOG_DIR"] = tempfile.mkdtemp(prefix="hub-llm-log-")
    environment["PYTHONPATH"] = os.pathsep.join(
        [str(REPO_ROOT), environment.get("PYTHONPATH", "")]
    ).rstrip(os.pathsep)
    completed = subprocess.run(
        [sys.executable, "-c", _PROBE, settings_module, MARK],
        cwd=str(REPO_ROOT),
        env=environment,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert completed.returncode == 0, completed.stderr[-2000:]
    return completed.stderr


@pytest.mark.parametrize("settings_module", DEPLOYED_ENVIRONMENTS)
def test_a_transport_warning_reaches_the_console_stream(settings_module):
    # Arrange
    environment = settings_module
    # Act
    stderr = _stderr_of(environment)
    # Assert
    assert MARK in stderr


# EOF
