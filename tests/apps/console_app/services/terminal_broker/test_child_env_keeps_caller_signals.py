"""Building a terminal child's environment must not touch the caller's signals.

Defect (card hub-ci-audit-test-70min-timeout-20261206): ``_prepare_child_env``
reset SIGPIPE/SIGCHLD/SIGWINCH to SIG_DFL in whatever process called it. Tests
call it in-process, so their pytest-xdist worker kept SIGPIPE at SIG_DFL, and a
later test in the same worker that wrote to a closed socket was killed by
SIGPIPE ("node down: Not properly terminated"). xdist then replaced the worker
and its loadgroup scheduler stalled until the job's 90-min timeout. The reset
now happens only in the forked child (``reset_child_signals`` in ``spawn``).

No mocks: a real BasePTY and Shell build their real environments; the CWD
they chdir to is restored afterwards.
"""

import os
import signal

import pytest

from apps.workspace.console_app.services.terminal_broker.session import BasePTY
from apps.workspace.console_app.services.terminal_broker.shell import Shell


@pytest.fixture
def restore_cwd():
    """_prepare_child_env really chdirs; put the CWD back."""
    saved = os.getcwd()
    yield
    os.chdir(saved)


def _shell() -> Shell:
    return Shell(
        shell_id="shell-sig",
        allocation_id="alloc-sig",
        username="alice",
        screen_session="scr-sig",
        command=["/bin/true"],
        project_slug="demo",
    )


@pytest.mark.guards(
    defect="_prepare_child_env set SIGPIPE to SIG_DFL in the caller; a later "
    "socket write killed the pytest worker"
)
def test_base_pty_child_env_leaves_caller_sigpipe_ignored(restore_cwd):
    # Arrange
    expected = signal.getsignal(signal.SIGPIPE)
    # Act
    BasePTY(pty_id="sig-test", username="alice")._prepare_child_env()
    # Assert
    assert signal.getsignal(signal.SIGPIPE) == expected


def test_shell_child_env_leaves_caller_sigpipe_ignored(restore_cwd):
    # Arrange
    expected = signal.getsignal(signal.SIGPIPE)
    # Act
    _shell()._prepare_child_env()
    # Assert
    assert signal.getsignal(signal.SIGPIPE) == expected


def test_shell_child_env_leaves_caller_sigchld_handler(restore_cwd):
    # Arrange
    expected = signal.getsignal(signal.SIGCHLD)
    # Act
    _shell()._prepare_child_env()
    # Assert
    assert signal.getsignal(signal.SIGCHLD) == expected
