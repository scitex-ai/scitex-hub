"""Shell exit / respawn / allocation-recovery callbacks (shared mode).

Extracted from ``_handlers_shared.py`` (512-line cap). These functions
are mutually recursive with each other (exit callback schedules respawn
and recovery, recovery re-installs the exit callback) so they live
together; ``_handlers_shared`` re-exports them for broker.py and tests.
"""

import logging
import socket
import threading
import time

from . import _alloc_workload
from ._alloc_cooldown import _get_cooldown, _hard_fail_info
from ._handler_utils import respawn_pty, send_state
from .session import SessionState
from .shell import MAX_RESPAWNS as SHELL_MAX_RESPAWNS

logger = logging.getLogger(__name__)


def _make_shell_exit_cb(broker, client: socket.socket):
    """Create exit callback for shell auto-respawn."""

    def on_exit(pty_id):
        with broker.lock:
            shell = broker.shells.get(pty_id)
        if not shell or shell.state != SessionState.RUNNING:
            return

        shell.cleanup_fd()
        shell.state = SessionState.EXITED
        send_state(broker, client, pty_id, "exited")

        # Check if allocation is still alive
        with broker.lock:
            alloc = broker.allocations.get(shell.allocation_id)
        if alloc and not alloc.check_alive():
            # The Hub now knows the job ended (timeout, node failure, ...),
            # but not why: no stop was recorded for it.
            _alloc_workload.record_ended(alloc, reason="lost")
            reason = alloc.get_failure_reason()
            shell.state = SessionState.DEAD
            alloc.decrement_shells()
            # The environment is gone: the status says stopped, and no
            # terminal re-attaches to the dead job. A new one is billed, so
            # it starts only when the user presses Restart (handle_restart_
            # shared keeps this allocation to recover from) or Start.
            with broker.lock:
                if broker.alloc_index.get((shell.username,)) == alloc.allocation_id:
                    broker.alloc_index.pop((shell.username,), None)
            send_state(
                broker,
                client,
                pty_id,
                "allocation_dead",
                extra={"reason": reason},
            )
            return

        # Intentional exit (ran >10s): reset counter so user never gets stuck
        if shell.last_spawn_time and (time.time() - shell.last_spawn_time > 10):
            shell.spawn_count = 0

        if shell.spawn_count < SHELL_MAX_RESPAWNS:
            backoff = (
                0.5 if shell.spawn_count == 0 else min(2 ** (shell.spawn_count - 1), 4)
            )
            timer = threading.Timer(
                backoff, _respawn_shell, args=(broker, pty_id, client)
            )
            timer.daemon = True
            timer.start()
        else:
            shell.state = SessionState.DEAD
            if alloc:
                alloc.decrement_shells()

    return on_exit


def _respawn_shell(broker, pty_id: str, client: socket.socket):
    """Respawn a shell after exit."""
    with broker.lock:
        shell = broker.shells.get(pty_id)
    if not shell or shell.state == SessionState.DEAD:
        return

    def on_fail():
        with broker.lock:
            alloc = broker.allocations.get(shell.allocation_id)
        if alloc:
            alloc.decrement_shells()

    respawn_pty(broker, shell, client, _make_shell_exit_cb, on_fail=on_fail)


def _auto_recover_allocation(
    broker,
    pty_id: str,
    shell,
    old_alloc,
    client: socket.socket,
):
    """Attempt to start a new allocation and respawn the shell inside it."""
    alloc_key = (shell.username,)

    # Check cooldown (hard failures only)
    last_info = _hard_fail_info.get(alloc_key)
    if last_info and time.time() - last_info[0] < _get_cooldown(last_info[2]):
        send_state(
            broker,
            client,
            pty_id,
            "dead",
            extra={"reason": "Please wait a moment before retrying"},
        )
        return

    send_state(broker, client, pty_id, "allocation_recovering")

    # Through ensure_allocation: shells of one user recover into ONE new
    # allocation (the index makes the others wait), and the start first waits
    # for the dead job to be released instead of attaching to it.
    from ._handlers_shared import ensure_allocation

    with broker.lock:
        if broker.alloc_index.get(alloc_key) == old_alloc.allocation_id:
            broker.alloc_index.pop(alloc_key, None)
        broker.allocations.pop(old_alloc.allocation_id, None)
    new_alloc, error = ensure_allocation(
        broker,
        {
            "username": old_alloc.username,
            "project_slug": old_alloc.project_slug,
            "container_path": old_alloc.container_path,
            "user_data_dir": str(old_alloc.host_user_dir),
            "project_dir": str(old_alloc.host_project_dir),
        },
        client,
    )
    if error is not None:
        send_state(
            broker,
            client,
            pty_id,
            "dead",
            extra={"reason": error.get("error") or "Could not restart environment"},
        )
        return

    with broker.lock:
        shell.allocation_id = new_alloc.allocation_id
        shell.command = new_alloc.get_shell_command(project_slug=old_alloc.project_slug)
        shell.spawn_count = 0

    def on_fail():
        new_alloc.decrement_shells()

    success = respawn_pty(broker, shell, client, _make_shell_exit_cb, on_fail=on_fail)
    if success:
        new_alloc.increment_shells()
        logger.info(
            f"Shell {pty_id[:8]}: auto-recovered into allocation {new_alloc.allocation_id[:8]}"
        )
    else:
        logger.error(f"Shell {pty_id[:8]}: auto-recovery respawn failed")


def handle_restart_shared(broker, msg: dict, client: socket.socket) -> dict:
    """Restart a shell: respawn if allocation alive, recover if dead.

    Sent only by the user's Restart button: recovering a dead allocation
    starts a new (billed) environment, which nothing else may do."""
    session_id = msg.get("session_id", "")
    with broker.lock:
        shell = broker.shells.get(session_id)

    if not shell:
        return {"status": "error", "error": "Shell not found"}

    with broker.lock:
        alloc = broker.allocations.get(shell.allocation_id)

    if alloc and alloc.check_alive():
        # Allocation is alive — just respawn the shell
        def on_fail():
            if alloc:
                alloc.decrement_shells()

        respawn_pty(broker, shell, client, _make_shell_exit_cb, on_fail=on_fail)
        return {"status": "ok", "session_id": session_id}

    # Allocation is dead — trigger recovery
    if alloc:
        threading.Timer(
            0,
            _auto_recover_allocation,
            args=(broker, session_id, shell, alloc, client),
        ).start()
    return {"status": "ok", "session_id": session_id}


# EOF
