"""Only an explicit start may start a user's computing environment.

The environment (the SLURM job a terminal runs in) is billed while it runs.
A terminal that connects -- a page load, a reconnect after the network or the
server went away, a second tab -- attaches to the running environment, and
never starts one by itself. Otherwise the idle stop, Stop and "Delete
workspace" were undone by the next page the user opened: the Hub shell
reconnects its terminal on every page.

A start is explicit when the user asked for it: the Start button on the
Workspace page (``env_start``), the Start button a stopped terminal shows
(the spawn message carries ``"start": true``), Restart after a session ended,
or an SSH login.
"""

from __future__ import annotations

from .allocation import AllocationState
from .session import SessionState

#: ``code`` of the spawn answer when the environment is stopped. The web side
#: closes the terminal with :data:`CLOSE_CODE_STOPPED` and the page offers Start.
ENVIRONMENT_STOPPED = "environment_stopped"

#: WebSocket close code for "your workspace is stopped" (no reconnect).
CLOSE_CODE_STOPPED = 4409


def start_requested(msg: dict) -> bool:
    """True when the spawn message carries the user's explicit start."""
    return msg.get("start") is True


def stopped_answer() -> dict:
    return {
        "status": "error",
        "code": ENVIRONMENT_STOPPED,
        "error": "Your SciTeX Workspace is stopped. Start it to open a terminal.",
    }


def environment_live(broker, username: str) -> bool:
    """True while the user's shared environment runs or is being started.

    A start that is under way (``env_start`` before its allocation is
    registered, or an allocation still STARTING) counts: a terminal opened
    right after Start waits for that start instead of being refused.
    """
    from . import _environment

    with broker.lock:
        alloc_id = broker.alloc_index.get((username,))
        alloc = broker.allocations.get(alloc_id) if alloc_id else None
    if alloc is not None and alloc.state in (
        AllocationState.READY,
        AllocationState.STARTING,
    ):
        return True
    with _environment._starts_lock:
        pending = _environment._starts.get(username)
        return bool(pending) and not pending.get("error") and not pending.get("done")


def legacy_session_live(broker, username: str) -> bool:
    """Per-tab mode: True while any terminal of the user runs."""
    with broker.lock:
        return any(
            s.username == username and s.state == SessionState.RUNNING
            for s in broker.sessions.values()
        )


def tell_stopped(broker, ptys) -> None:
    """Tell the terminals of stopped PTYs that the environment is stopped.

    The page then shows Start instead of reconnecting (a reconnect would be
    answered with :func:`stopped_answer` anyway)."""
    from ._handler_utils import send_state

    for pty in ptys:
        sock = getattr(pty, "client_socket", None)
        if sock is not None:
            send_state(broker, sock, pty.pty_id, ENVIRONMENT_STOPPED)


# EOF
