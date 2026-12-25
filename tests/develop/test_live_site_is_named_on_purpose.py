"""A test run never finds a running site by itself (tests/_live_site.py)."""

import re
from pathlib import Path

import pytest

from tests import _live_site

TESTS = Path(__file__).resolve().parents[1]
GUESSED = re.compile(
    r"""SCITEX_BASE_URL["'],\s*["']http|^BASE_URL\s*=\s*["']http://(127|localhost)""",
    re.MULTILINE,
)


def test_no_test_guesses_the_address_of_a_site():
    # Arrange
    files = TESTS.rglob("*.py")
    # Act
    guessing = [str(p.relative_to(TESTS)) for p in files if GUESSED.search(p.read_text())]
    # Assert
    assert guessing == [], "take the address from tests/_live_site.py"


@pytest.mark.parametrize(
    "environ, expected",
    [
        ({}, ""),
        ({"SCITEX_BASE_URL": " "}, ""),
        ({"SCITEX_BASE_URL": "http://127.0.0.1:8000/"}, "http://127.0.0.1:8000"),
    ],
)
def test_the_address_is_what_was_named(environ, expected):
    # Arrange
    # Act
    named = _live_site.address(environ)
    # Assert
    assert named == expected


# EOF
