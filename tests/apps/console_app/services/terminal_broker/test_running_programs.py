"""What keeps a Workspace from being restarted: programs, not idle shells.

``programs_in`` reads the listing one job step prints. The lines are in the
form the probe gave on a real apptainer instance (2026-12-22). No mocks.
"""

from __future__ import annotations

import pytest

from apps.workspace.console_app.services.terminal_broker._running_programs import (
    END,
    START,
    programs_in,
)


def _listing(*processes) -> str:
    """The probe's output for ``(pid, name, state, *args)`` processes."""
    lines = [
        f"{pid} ({name}) {state} 0 1 1 0\t" + "\x01".join(args) + "\x01"
        for pid, name, state, *args in processes
    ]
    return "\n".join(["noise", START, *lines, END, ""])


INIT = (1, "appinit", "S", "appinit")
PROMPT = (20, "bash", "S", "/bin/bash", "-l")


@pytest.mark.parametrize(
    "processes, programs",
    [
        ([INIT], []),
        ([INIT, PROMPT], []),
        ([INIT, PROMPT, (30, "zsh", "S", "-zsh")], []),
        ([INIT, PROMPT, (30, "python3", "S", "python3", "fit.py")], ["python3"]),
        ([INIT, PROMPT, (30, "bash", "S", "bash", "run.sh")], ["bash"]),
        ([INIT, PROMPT, (30, "sh", "S", "sh", "-c", "wait")], ["sh"]),
        ([INIT, (20, "bash", "R", "/bin/bash", "-l")], ["bash"]),
        ([INIT, (30, "tmux: server", "S", "tmux")], ["tmux: server"]),
        ([INIT, PROMPT, (30, "sleep", "Z")], []),
    ],
    ids=[
        "nothing", "a prompt", "a nested prompt", "a program", "a script",
        "a command", "a busy loop", "a multiplexer", "a zombie",
    ],
)  # fmt: skip
def test_only_shells_at_their_prompt_do_not_count(processes, programs):
    # Arrange
    listing = _listing(*processes)
    # Act
    found = programs_in(listing)
    # Assert
    assert found == programs


@pytest.mark.parametrize(
    "listing",
    ["", "srun: error: Unable to create step", f"{START}\n1 (appinit) S 0\tappinit\n"],
    ids=["nothing", "an error", "cut off"],
)
def test_a_listing_that_is_not_whole_is_not_known(listing):
    # Arrange
    text = listing
    # Act
    found = programs_in(text)
    # Assert
    assert found is None
