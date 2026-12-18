"""A library that logs a traceback line by line makes ONE group, not one per line.

Measured on dev (2026-12-04): paramiko's transport logs every traceback line
as its own ERROR record for each SSH scanner hitting the gateway, which made
17 groups and ~1,600 events in 75 minutes.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.django_db

PARAMIKO_STYLE_LINES = (
    "Exception (server): Error reading SSH protocol banner",
    "Traceback (most recent call last):",
    '  File "/usr/local/lib/python3.11/site-packages/paramiko/transport.py", line 2227, in _check_banner',
    "    buf = self.packetizer.readline(timeout)",
    "          ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^",
    "EOFError",
    "",
    "During handling of the above exception, another exception occurred:",
    '  File "/usr/local/lib/python3.11/site-packages/paramiko/transport.py", line 2043, in run',
    "    self._check_banner()",
    "paramiko.ssh_exception.SSHException: Error reading SSH protocol banner",
)


def _log_traceback_line_by_line(logger):
    for line in PARAMIKO_STYLE_LINES:
        logger.error(line)


def test_traceback_fragments_fold_into_one_group(capture):
    # Arrange
    from apps.infra.errors_app.event import FOLDED_TITLE
    from apps.infra.errors_app.models import ErrorGroup

    # Act
    _log_traceback_line_by_line(capture)
    # Assert
    folded = ErrorGroup.objects.get(title__endswith=FOLDED_TITLE)
    assert folded.count == 8


def test_the_meaningful_lines_keep_their_own_groups(capture):
    # Arrange
    from apps.infra.errors_app.models import ErrorGroup

    # Act
    _log_traceback_line_by_line(capture)
    # Assert
    # banner line, EOFError, SSHException line, and the one folded group
    assert ErrorGroup.objects.count() == 4


def test_a_second_scanner_hit_adds_to_the_same_groups(capture):
    # Arrange
    from apps.infra.errors_app.models import ErrorGroup

    _log_traceback_line_by_line(capture)
    # Act
    _log_traceback_line_by_line(capture)
    # Assert
    assert ErrorGroup.objects.count() == 4


def test_an_ordinary_error_message_is_not_folded():
    # Arrange
    from apps.infra.errors_app.event import is_traceback_fragment

    # Act
    folded = is_traceback_fragment("Template clone returned falsy")
    # Assert
    assert folded is False
