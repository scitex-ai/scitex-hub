"""The running site that some tests talk to: named on purpose, never guessed.

It used to be ``http://127.0.0.1:8000`` unless ``SCITEX_BASE_URL`` said otherwise.
On a machine that also runs a site there, a full test run signed in to it and
searched on it (2026-12-25). Without the variable these tests are skipped.
"""

import os

import pytest

ENV = "SCITEX_BASE_URL"
WHY = f"talks to a running site: set {ENV}, e.g. {ENV}=http://127.0.0.1:8000"


def address(environ=os.environ) -> str:
    """The site's address without a slash at the end; empty when none is named."""
    return environ.get(ENV, "").strip().rstrip("/")


def required() -> str:
    """The address, for a fixture; skips the test when none is named."""
    named = address()
    if not named:
        pytest.skip(WHY)
    return named


# EOF
