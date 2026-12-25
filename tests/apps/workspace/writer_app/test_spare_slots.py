"""One compose file is right with a scitex-writer that knows spares, and without."""

import logging
import os
import subprocess
import sys

import pytest

from apps.workspace.writer_app.services.writer.slot_compile import SLOTS
from apps.workspace.writer_app.services.writer.spare_slots import (
    AT_ONCE,
    name_only_what_may_work,
)

FOUR = "/slots/1:/slots/2:/slots/3:/slots/4"


def _after(installed, **environ):
    name_only_what_may_work(environ, installed)
    return environ[SLOTS]


@pytest.mark.parametrize("installed", ["2.57.1", "2.59.0", "2.60.0rc1"])
def test_a_writer_without_spares_gets_only_those_that_may_work(installed):
    # Arrange
    environ = {SLOTS: FOUR, AT_ONCE: "2"}
    # Act
    named = _after(installed, **environ)
    # Assert
    assert named == "/slots/1:/slots/2"


@pytest.mark.parametrize("installed", ["2.60.0", "2.61.3"])
def test_a_writer_with_spares_gets_all(installed):
    # Arrange
    environ = {SLOTS: FOUR, AT_ONCE: "2"}
    # Act
    named = _after(installed, **environ)
    # Assert
    assert named == FOUR


@pytest.mark.parametrize("at_once", ["0", "two", "-1"])
def test_an_unusable_number_leaves_none(at_once):
    # Arrange
    environ = {SLOTS: FOUR, AT_ONCE: at_once}
    # Act
    named = _after("2.59.0", **environ)
    # Assert
    assert named == ""


@pytest.mark.parametrize(
    "environ", [{SLOTS: ""}, {SLOTS: FOUR}, {SLOTS: FOUR, AT_ONCE: "4"}]
)
def test_nothing_to_do_changes_nothing(environ):
    # Arrange
    before = environ[SLOTS]
    # Act
    named = _after("2.59.0", **environ)
    # Assert
    assert named == before


def test_the_log_says_it(caplog):
    # Arrange
    logger = logging.getLogger("scitex")
    logger.addHandler(caplog.handler)
    # Act
    try:
        _after("2.59.0", **{SLOTS: FOUR, AT_ONCE: "2"})
    finally:
        logger.removeHandler(caplog.handler)
    # Assert
    assert "2 of 4 are used" in caplog.text


def test_it_happens_when_the_server_starts():
    # Arrange
    code = (
        "import importlib.metadata as m; real = m.version\n"
        "m.version = lambda name: '2.59.0' if name == 'scitex-writer' else real(name)\n"
        "import django, os; django.setup(); print('NAMED', os.environ['%s'])" % SLOTS
    )
    environ = {**os.environ, SLOTS: FOUR, AT_ONCE: "2"}
    # Act
    done = subprocess.run(
        [sys.executable, "-c", code], env=environ, capture_output=True, text=True
    )
    # Assert
    assert "NAMED /slots/1:/slots/2\n" in done.stdout, done.stderr[-1500:]
