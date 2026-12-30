"""A linter whose rules do not load is named when the Hub starts.

The collision is a real one: scitex-dev's own loader is given a provider that
declares a rule the engine has already.
"""

import logging
from functools import partial
from types import SimpleNamespace

import pytest
from scitex_dev.linter._plugin_loader import _iter_entry_points, load_plugins
from scitex_dev.linter._rules import ALL_RULES

from apps.infra.llm_app.assistant import code_check, lint_feedback
from apps.infra.llm_app.checks import check_the_code_check_works


class _OldPackage:
    """A provider that still declares an engine rule, as an old package did."""

    name = "old-package"
    value = "old_package._linter_plugin:get_plugin"
    dist = None

    @staticmethod
    def load():
        return lambda: {"rules": [ALL_RULES["STX-S002"]]}


def _points():
    return [*_iter_entry_points("scitex_dev.linter.plugins"), _OldPackage()]


COLLIDING = partial(load_plugins, entry_points_iter=_points)


def test_the_rules_of_the_installed_packages_load():
    # Arrange
    # Act
    why = code_check.problem()
    # Assert
    assert why == ""


def test_a_collision_names_the_rule_and_the_packages():
    # Arrange
    # Act
    why = code_check.problem(COLLIDING)
    # Assert
    assert ("STX-S002" in why, "scitex-session" in why) == (True, True)


@pytest.fixture(name="said")
def _said():
    """The records the ``scitex`` logger gets."""
    records = []
    handler = logging.Handler(logging.ERROR)
    handler.emit = records.append
    log = logging.getLogger("scitex")
    log.addHandler(handler)
    yield records
    log.removeHandler(handler)


@pytest.mark.parametrize(
    "load, works, errors", [(None, True, 0), (COLLIDING, False, 1)]
)
def test_the_start_says_it_loudly_and_only_then(said, load, works, errors):
    # Arrange
    # Act
    answer = code_check.say_at_start(load)
    # Assert
    assert (answer, len(said)) == (works, errors)


def test_the_check_command_is_quiet_when_all_is_well():
    # Arrange
    # Act
    found = check_the_code_check_works(None)
    # Assert
    assert found == []


def test_the_check_command_warns_of_a_collision():
    # Arrange
    # Act
    found = check_the_code_check_works(None, load=COLLIDING)
    # Assert
    assert [warning.id for warning in found] == ["llm_app.W003"]


def test_a_check_that_could_not_run_in_a_workspace_is_logged(said):
    # Arrange
    report = lint_feedback.LintReport(error="RuntimeError: exit 1")
    action = SimpleNamespace(workspace_lint=lambda _ctx, _paths: report)
    change = SimpleNamespace(path="scripts/plot.py", event="create")
    result = SimpleNamespace(ok=True, changed=[change], data={}, lint=None)
    # Act
    lint_feedback.lint_step(action, None, result)
    # Assert
    assert [record.getMessage() for record in said] == [
        "The code the assistant wrote was NOT checked in the Workspace: "
        "RuntimeError: exit 1"
    ]
