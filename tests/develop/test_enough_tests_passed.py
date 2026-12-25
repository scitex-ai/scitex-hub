"""The suite runs without a named site, and a run that skipped it is red."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests import _enough_passed

ROOT = Path(__file__).resolve().parents[2]
ONE_TEST = (
    "tests/develop/test_live_site_is_named_on_purpose.py"
    "::test_no_test_guesses_the_address_of_a_site"
)


def _run(**more: str) -> subprocess.CompletedProcess:
    """One plain test in a pytest of its own, with no site named."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    for name in ("SCITEX_BASE_URL", _enough_passed.ENV):
        env.pop(name, None)
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", ONE_TEST],
        cwd=ROOT,
        env=env | more,
        capture_output=True,
        text=True,
        timeout=300,
    )


def test_a_plain_test_runs_although_no_site_is_named():
    # Arrange
    more = {}
    # Act
    done = _run(**more)
    # Assert
    assert "1 passed" in done.stdout, (done.stdout + done.stderr)[-2000:]


@pytest.mark.parametrize("more, code", [({}, 0), ({_enough_passed.ENV: "1"}, 1)])
def test_a_run_as_the_whole_suite_is_red_with_one_test(more, code):
    # Arrange
    wanted = code
    # Act
    done = _run(**more)
    # Assert
    assert done.returncode == wanted, (done.stdout + done.stderr)[-2000:]


@pytest.mark.parametrize(
    "passed, parts, enough",
    [
        (0, "", True),
        (0, "1", False),
        (14_999, "1", False),
        (15_000, "1", True),
        (0, "2", False),
        (7_499, "2", False),
        (7_500, "2", True),
    ],
)
def test_a_part_must_pass_its_share(passed, parts, enough):
    # Arrange
    environ = {_enough_passed.ENV: parts}
    # Act
    text = _enough_passed.complaint(passed, environ)
    # Assert
    assert (text == "") is enough


def test_the_workflow_says_in_how_many_parts_it_runs():
    # Arrange
    folder = ROOT / ".github/workflows"
    # Act
    text = (folder / "pytest-matrix-on-ubuntu-py3-11-3-12-3-13.yml").read_text()
    # Assert
    assert f"{_enough_passed.ENV}: " in text


# EOF
