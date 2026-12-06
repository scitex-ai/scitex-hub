"""The vitest fixtures are exact copies of what scitex-security ships.

The password generator lives in ``scitex_security.password``. The browser-side
tests (tests/ts/tools_app/password-generator.test.ts) run under Node, which has
no Python package, so they read copies of the rule set and the JavaScript
reference code from tests/ts/tools_app/fixtures/. These tests keep the copies
honest: after a scitex-security upgrade that changes either, they fail until
the fixtures are refreshed (and the TypeScript page logic is checked against
the new rules).
"""

from __future__ import annotations

import json
from pathlib import Path

from scitex_security.password import rules, snippets

FIXTURES = Path(__file__).resolve().parents[3] / "ts" / "tools_app" / "fixtures"


def test_rules_fixture_is_the_package_rule_set():
    # Arrange
    fixture = json.loads((FIXTURES / "password-rules.json").read_text("utf-8"))
    # Act
    package = rules()
    # Assert
    assert fixture == package


def test_javascript_reference_fixture_is_the_package_snippet():
    # Arrange
    fixture = (FIXTURES / "password-reference.javascript").read_text("utf-8")
    # Act
    package = snippets()["javascript"]
    # Assert
    assert fixture == package
