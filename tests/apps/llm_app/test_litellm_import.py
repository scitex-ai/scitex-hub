"""A failed first LiteLLM import must not poison the next one.

Each scenario runs in a fresh interpreter: the test session has already
imported LiteLLM (tests/conftest.py), and only a process that has not can
reproduce a failing *first* import. The failure is injected with a meta-path
finder that raises once while ``litellm/__init__`` is still running, after
``litellm._logging`` has finished loading and attached its handlers, and
before the package defines ``request_correlation_in_logs``. LiteLLM itself is
real and unpatched.
"""

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytest.importorskip("litellm")

REPO_ROOT = Path(__file__).resolve().parents[3]

FAIL_ONCE = textwrap.dedent(
    """
    import importlib.abc
    import json
    import logging
    import sys

    INJECTED = "injected failure inside litellm/__init__"


    class FailOnceInsideLitellmInit(importlib.abc.MetaPathFinder):
        fired = False

        def find_spec(self, name, path=None, target=None):
            if self.fired or not name.startswith("litellm."):
                return None
            package = sys.modules.get("litellm")
            log_module = sys.modules.get("litellm._logging")
            if package is None or log_module is None:
                return None
            if not hasattr(log_module, "verbose_logger"):
                return None  # _logging itself is still loading
            if hasattr(package, "request_correlation_in_logs"):
                return None  # too late to reproduce the partial package
            type(self).fired = True
            raise ImportError(INJECTED)


    sys.meta_path.insert(0, FailOnceInsideLitellmInit())


    def log_through_litellm():
        try:
            logging.getLogger("LiteLLM").error("probe record")
        except Exception as exc:
            return f"{type(exc).__name__}: {exc}"
        return "logged"
    """
)


def _observe(body: str) -> dict:
    result = subprocess.run(
        [sys.executable, "-c", FAIL_ONCE + textwrap.dedent(body)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if result.returncode != 0:
        raise RuntimeError(f"scenario crashed:\n{result.stderr}")
    return json.loads(result.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def plain_reimport():
    """Positive control: a plain re-import after the failure (no cleanup)."""
    return _observe(
        """
        try:
            import litellm
            first = "imported"
        except ImportError as exc:
            first = str(exc)
        import litellm
        print(json.dumps({"first": first, "log": log_through_litellm()}))
        """
    )


@pytest.fixture(scope="module")
def guarded_reimport():
    return _observe(
        """
        from apps.infra.llm_app.litellm_import import import_litellm

        try:
            import_litellm()
            first = "imported"
        except ImportError as exc:
            first = str(exc)
        stale = sorted(n for n in sys.modules if n.startswith("litellm"))
        litellm = import_litellm()
        print(json.dumps({
            "first": first,
            "stale": stale,
            "flag": litellm.request_correlation_in_logs,
            "log": log_through_litellm(),
        }))
        """
    )


def test_injected_failure_reproduces_the_poisoned_logging_filter(plain_reimport):
    # Arrange
    expected = "AttributeError: module 'litellm' has no attribute 'request_correlation_in_logs'"

    # Act
    observed = plain_reimport["log"]

    # Assert
    assert observed == expected, plain_reimport


def test_import_litellm_reraises_the_original_import_error(guarded_reimport):
    # Arrange
    expected = "injected failure inside litellm/__init__"

    # Act
    observed = guarded_reimport["first"]

    # Assert
    assert observed == expected, guarded_reimport


def test_import_litellm_failure_leaves_no_litellm_modules(guarded_reimport):
    # Arrange
    expected = []

    # Act
    observed = guarded_reimport["stale"]

    # Assert
    assert observed == expected, guarded_reimport


def test_import_litellm_retry_returns_complete_package(guarded_reimport):
    # Arrange
    expected = False

    # Act
    observed = guarded_reimport["flag"]

    # Assert
    assert observed is expected, guarded_reimport


def test_import_litellm_retry_logs_without_filter_error(guarded_reimport):
    # Arrange
    expected = "logged"

    # Act
    observed = guarded_reimport["log"]

    # Assert
    assert observed == expected, guarded_reimport
