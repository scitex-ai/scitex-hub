"""Shared allocation handlers for the terminal broker.

These functions implement the sbatch + srun --overlap spawn pattern.
They receive the broker instance as the first argument to access
shared state (allocations, shells, indexes).

Split for the 512-line cap:
- ``_alloc_cooldown``  — hard-failure cooldown state + escalation math.
- ``_shell_recovery``  — exit/respawn/allocation-recovery callbacks.
Both are re-exported here so broker.py and tests keep their import paths.
"""

import base64
import logging
import socket
import threading
import time
import uuid
from pathlib import Path

from apps.workspace.console_app.views.terminal.config import SLURM_TIME_LIMIT_SECONDS

from ..workspace_image import ImageRefused, admit
from . import _retiring
from ._alloc_cooldown import _get_cooldown, _hard_fail_info
from ._handler_utils import send_state
from ._image_note import image_note, say_image_soon, send_note
from ._paths import broker_user_data_root
from ._shell_recovery import _make_shell_exit_cb, handle_restart_shared
from ._start_intent import (
    environment_live,
    start_requested,
    stopped_answer,
    tell_stopped,
)
from .allocation import Allocation, AllocationState
from .session import SessionState
from .shell import Shell

logger = logging.getLogger(__name__)

__all__ = [
    "handle_spawn_shared",
    "handle_restart_shared",
    "handle_stop_allocation",
    "stop_all_allocations",
    "ensure_allocation",
]


def _wait_for_node_or_fail(broker, client, alloc_key) -> tuple[bool, str]:
    """Wait for node to be ready, using daemon if available.

    Returns (ready, error). For transient issues (RECOVERING), waits up to 60s.
    For hard failures (DOWN, not installed), returns immediately.
    """
    from .slurm_health import ensure_node_ready, get_daemon

    ready, err = ensure_node_ready()
    if ready:
        return True, ""

    if err == "recovering":
        # Node is being recovered by daemon — wait for it
        send_state(broker, client, "", "allocation_starting")
        daemon = get_daemon()
        if daemon:
            logger.info("Node recovering — waiting for daemon to fix it")
            ready, err = daemon.wait_for_ready(timeout=60.0)
            if ready:
                return True, ""
        return False, err or "Computing environment did not become ready in time"

    # Hard failure — apply escalating cooldown
    existing = _hard_fail_info.get(alloc_key)
    fail_count = (existing[2] + 1) if existing else 0
    _hard_fail_info[alloc_key] = (time.time(), err, fail_count)
    return False, err


def handle_spawn_shared(broker, msg: dict, client: socket.socket) -> dict:
    """Shared spawn: one sbatch per (user, project), shells via srun --overlap."""
    username = msg["username"]
    project_slug = msg["project_slug"]
    screen_session = msg.get("screen_session", "scitex-0")
    shell_key = (username, screen_session)

    # 0. Resolve model provider SERVER-SIDE (registry validation + API-key
    # lookup from the encrypted llm_app store) BEFORE any allocation work.
    # Fail-loud: the error string is user-safe and never contains the key.
    from apps.workspace.console_app.services.terminal_provider import (
        TerminalProviderError,
        resolve_spawn_provider,
    )

    try:
        provider, provider_env = resolve_spawn_provider(msg)
    except TerminalProviderError as exc:
        logger.warning(
            "Shell spawn rejected for %s: provider %r invalid or unusable",
            username,
            msg.get("provider"),
        )
        return {"status": "error", "error": str(exc)}

    # 1. Check for existing shell to reattach
    with broker.lock:
        existing_shell_id = broker.shell_index.get(shell_key)
        existing_shell = (
            broker.shells.get(existing_shell_id) if existing_shell_id else None
        )
        if (
            existing_shell
            and existing_shell.state == SessionState.RUNNING
            and existing_shell.fd is not None
        ):
            # Env cannot change on a live PTY — reattaching with a
            # DIFFERENT provider would silently keep the old backend, so
            # fail loud and point the user at a fresh session instead.
            running_provider = getattr(existing_shell, "provider", provider)
            if running_provider != provider:
                return {
                    "status": "error",
                    "error": (
                        f"Terminal session '{screen_session}' is already "
                        f"running with provider '{running_provider}'. "
                        f"Open a new terminal tab to use '{provider}'."
                    ),
                }
            # Replay scrollback before starting live output
            scrollback = existing_shell.get_scrollback()
            if scrollback:
                broker._send_message(
                    client,
                    {
                        "action": "output",
                        "session_id": existing_shell_id,
                        "data": base64.b64encode(scrollback).decode("ascii"),
                    },
                )
            existing_shell.client_socket = client
            existing_shell.on_exit_callback = _make_shell_exit_cb(broker, client)
            existing_shell.start_reader(broker._make_output_callback(client))
            # cd to project dir if project changed
            if existing_shell.last_project_slug != project_slug:
                from scitex_hub._utils._project_nav import build_switch_command

                cd_cmd = build_switch_command(username, project_slug)
                existing_shell.write(f"{cd_cmd}\n".encode())
                existing_shell.last_project_slug = project_slug
            say_image_soon(broker, client, existing_shell, msg)
            logger.info(f"Shell {existing_shell_id[:8]}: reattaching")
            return {"status": "ok", "session_id": existing_shell_id}

    # 2. Attach to the running environment. Connecting a terminal never
    #    starts one: only the user's explicit start does (_start_intent).
    if not start_requested(msg) and not environment_live(broker, username):
        return stopped_answer()
    alloc, error = ensure_allocation(broker, msg, client)
    if error is not None:
        return error
    alloc.attached_at = time.time()  # in use before its shell is registered

    # 3. Spawn shell inside allocation. Resolve broker-visible project_dir so
    # BasePTY chdirs to the project root before fork (falls back to HOME → /tmp
    # if the path is missing, e.g. first-time user — no silent swallow).
    broker_project_dir = broker_user_data_root() / username / "proj" / project_slug
    shell_id = str(uuid.uuid4())
    shell = Shell(
        shell_id=shell_id,
        allocation_id=alloc.allocation_id,
        username=username,
        screen_session=screen_session,
        command=alloc.get_shell_command(project_slug=project_slug),
        project_dir=broker_project_dir,
        provider=provider,
        provider_env=provider_env,
        project_slug=project_slug,
    )

    if not shell.spawn():
        detail = getattr(shell, "last_error", "")
        error_msg = (
            f"Failed to open terminal: {detail}"
            if detail
            else "Failed to open terminal"
        )
        logger.error(f"Shell {shell_id[:8]}: spawn failed — {detail!r}")
        return {"status": "error", "error": error_msg}

    shell.client_socket = client
    # last_project_slug is set in Shell.__init__ — assigning it here would be
    # after the fork and therefore too late to reach the child's environment.
    shell.on_exit_callback = _make_shell_exit_cb(broker, client)
    shell.start_reader(broker._make_output_callback(client))
    alloc.increment_shells()

    # Dismiss the "Starting computing environment..." spinner on the frontend
    send_state(broker, client, shell_id, "running")

    # Inject cd and MOTD after shell initializes
    from apps.workspace.console_app.views.terminal.config import SHOW_MOTD

    def _inject_init():
        note = image_note(broker, shell, msg)
        time.sleep(0.5)
        # cd is handled by _build_shell_command via SCITEX_PROJECT env var;
        # only clear the screen here for clean initial appearance
        shell.write(b"clear\n")
        if not (SHOW_MOTD or note):
            return
        time.sleep(0.8)
        send_note(broker, client, shell_id, note)
        if not SHOW_MOTD:
            return
        # Send MOTD directly to client (not through shell)
        motd = (
            "\r\n"
            "\x1b[1;36m  Welcome to SciTeX Hub\x1b[0m\r\n"
            "\r\n"
            "\x1b[0;36m  1. Type \x1b[1mclaude\x1b[0;36m, "
            "\x1b[1mcodex\x1b[0;36m, or "
            "\x1b[1mgemini\x1b[0;36m and hit Enter\x1b[0m\r\n"
            "\x1b[0;36m  2. Subscribe to and sign in to "
            "their services\x1b[0m\r\n"
            "\x1b[0;36m  3. Ask agents anything about research, "
            "including SciTeX usage and app creation\x1b[0m\r\n"
            "\r\n"
            "\x1b[0;90m  To hide this message: "
            "set SCITEX_HUB_SHOW_MOTD=false in config\x1b[0m"
            "\r\n\r\n"
        ).encode()
        try:
            broker._send_message(
                client,
                {
                    "action": "output",
                    "session_id": shell_id,
                    "data": base64.b64encode(motd).decode("ascii"),
                },
            )
        except OSError:
            pass  # the page left within the second (a reload): nothing to greet

    init_thread = threading.Thread(target=_inject_init, daemon=True)
    init_thread.start()

    with broker.lock:
        broker.shells[shell_id] = shell
        broker.shell_index[shell_key] = shell_id

    return {"status": "ok", "session_id": shell_id}


def ensure_allocation(broker, msg: dict, client, on_wait=None):
    """Return ``(allocation, None)`` once the user's allocation is READY, or
    ``(None, error_answer)``.

    One allocation per user. A new allocation is put into the index while it
    is STARTING, so a terminal tab and the Workspace page that start at the
    same time wait for one sbatch instead of racing two. ``client`` may be
    None (the Workspace page starts without a terminal attached).

    A start right after a stop first waits until SLURM has released the
    previous job (``_retiring.settle``; ``on_wait`` is called when it has to
    wait), then attaches to a live job or submits exactly one. A stop during
    that wait withdraws the start; nothing is submitted."""
    username = msg["username"]
    project_slug = msg["project_slug"]
    alloc_key = (username,)

    with broker.lock:
        alloc_id = broker.alloc_index.get(alloc_key)
        alloc = broker.allocations.get(alloc_id) if alloc_id else None

    if alloc is not None and alloc.state == AllocationState.STARTING:
        # Another tab is already starting this allocation — wait (it may
        # first wait for the previous session to be released).
        deadline = time.time() + _retiring.SETTLE_TIMEOUT + 180
        while time.time() < deadline and alloc.state == AllocationState.STARTING:
            time.sleep(1)
        if alloc.state != AllocationState.READY:
            return None, {
                "status": "error",
                "error": "Environment startup timed out, please retry",
            }
        return alloc, None

    if alloc is not None and alloc.state == AllocationState.READY:
        return alloc, None

    # Cooldown: only for hard failures (node DOWN, SLURM not installed)
    last_info = _hard_fail_info.get(alloc_key)
    if last_info:
        last_fail, last_reason, fail_count = last_info
        cooldown = _get_cooldown(fail_count)
        elapsed = time.time() - last_fail
        if elapsed < cooldown:
            wait = int(cooldown - elapsed)
            return None, {
                "status": "error",
                "error": f"{last_reason} (retrying in {wait}s)",
            }

    try:
        image = admit(username, msg.get("container_path", ""))
    except ImageRefused as exc:
        return None, {"status": "error", "error": str(exc)}

    alloc = Allocation(
        username=username,
        project_slug=project_slug,
        container_path=image.node,
        host_user_dir=Path(msg["user_data_dir"]),
        host_project_dir=Path(msg["project_dir"]),
        time_limit_seconds=SLURM_TIME_LIMIT_SECONDS,
    )
    alloc.image_path = image.hub
    alloc.state = AllocationState.STARTING
    with broker.lock:
        racing_id = broker.alloc_index.get(alloc_key)
        racing = broker.allocations.get(racing_id) if racing_id else None
        if racing is not None and racing.state != AllocationState.DEAD:
            alloc = None  # someone else registered one first; use theirs
        else:
            broker.allocations[alloc.allocation_id] = alloc
            broker.alloc_index[alloc_key] = alloc.allocation_id
    if alloc is None:
        return ensure_allocation(broker, msg, client, on_wait)
    if client is not None:
        send_state(broker, client, "", "allocation_starting")

    def _drop():
        with broker.lock:
            if broker.alloc_index.get(alloc_key) == alloc.allocation_id:
                broker.alloc_index.pop(alloc_key, None)
            broker.allocations.pop(alloc.allocation_id, None)

    def _fail(reason: str):
        existing = _hard_fail_info.get(alloc_key)
        fail_count = (existing[2] + 1) if existing else 0
        _hard_fail_info[alloc_key] = (time.time(), reason, fail_count)
        _drop()
        return None, {"status": "error", "error": reason}

    def _still_wanted() -> bool:
        with broker.lock:
            return broker.alloc_index.get(alloc_key) == alloc.allocation_id

    # 1. The previous session first: never attach to a job that is being
    #    released, never submit beside it. Not a hard failure if it times out.
    def _waiting():
        alloc.resuming = True  # whoever started it, the page says "Resuming"
        if on_wait is not None:
            on_wait()

    existing_jobs, settle_error = _retiring.settle(
        username, on_wait=_waiting, keep_waiting=_still_wanted
    )
    if existing_jobs is None:
        _drop()
        return None, {"status": "error", "error": settle_error, "transient": True}

    # 2. Wait for node to be ready (waits for daemon recovery if needed)
    node_ready, node_err = _wait_for_node_or_fail(broker, client, alloc_key)
    if not node_ready:
        _drop()
        return None, {"status": "error", "error": node_err, "transient": True}

    # 3. Attach to the live job, or submit exactly one.
    if len(existing_jobs) > 1:
        logger.error(
            f"Multiple SLURM terminal jobs for {username}: {existing_jobs}. "
            f"This should not happen — cancelling extras."
        )
        # Cancel all but the first, then attach to the first
        for extra_jid in existing_jobs[1:]:
            _retiring.cancel(username, extra_jid)

    if existing_jobs:
        # Attach to existing job instead of creating duplicate
        logger.info(
            f"Found existing SLURM job {existing_jobs[0]} for {username}, attaching"
        )
        if not alloc.attach_to_existing(existing_jobs[0]):
            return _fail(alloc.last_error or "Failed to attach to the running SciTeX Workspace")
    elif not alloc.start():
        return _fail(alloc.last_error or "Failed to start SciTeX Workspace")

    alloc.state = AllocationState.READY  # start()/attach returned True: ready
    _hard_fail_info.pop(alloc_key, None)  # clear cooldown on success
    with broker.lock:
        still_wanted = broker.alloc_index.get(alloc_key) == alloc.allocation_id
    if not still_wanted:
        # Stopped while it was starting: do not leave the job running.
        alloc.stop()
        return None, {"status": "error", "error": "Stopped while starting"}
    return alloc, None


def handle_stop_allocation(
    broker, msg: dict, *, reason: str = "user", unless_terminal: bool = False
) -> dict:
    """Stop a shared allocation and all its shells, recording *reason*.

    ``unless_terminal``: answer ``busy`` and stop nothing when a terminal of
    the user is in use (``_environment.terminal_in_use``), checked under the
    lock that takes the allocation away."""
    from ._environment import terminal_in_use

    username = msg.get("username", "")
    alloc_key = (username,)  # matches per-user key in handle_spawn_shared

    closed = []
    with broker.lock:
        if unless_terminal and terminal_in_use(
            [s for s in broker.shells.values() if s.username == username]
        ):
            return {"status": "busy"}
        alloc_id = broker.alloc_index.pop(alloc_key, None)
        alloc = broker.allocations.pop(alloc_id, None) if alloc_id else None
        if alloc:
            dead_shells = [
                sid
                for sid, s in broker.shells.items()
                if s.allocation_id == alloc.allocation_id
            ]
            for sid in dead_shells:
                shell = broker.shells.pop(sid, None)
                if shell:
                    shell.close()
                    closed.append(shell)
            broker.shell_index = {
                k: v for k, v in broker.shell_index.items() if v not in dead_shells
            }

    tell_stopped(broker, closed)  # open terminals offer Start, nothing else
    if alloc:
        # Record the reason BEFORE stopping: alloc.stop() closes a still-open
        # row as a plain completion. A reason written earlier (the idle
        # reaper's) is kept, because only open rows change.
        _close_terminal_workloads(username, reason=reason)
        # Retire the job now (a start meanwhile waits for it) and cancel it in
        # the background: on a slow controller each scancel takes up to 10 s,
        # and Stop/Delete answer the page, which gives up after 15 s.
        _retiring.retire(username, alloc.job_id or "")
        threading.Thread(
            target=_stop_until_gone, args=(username, alloc), daemon=True, name="stop"
        ).start()
        return {"status": "ok"}
    return {"status": "error", "error": "No active session found"}


def _stop_until_gone(username: str, alloc) -> None:
    """Stop ``alloc``, then keep cancelling its job until SLURM no longer
    runs it (a lost scancel would otherwise leave it running, and billing,
    until its time limit)."""
    alloc.stop()
    if alloc.job_id:
        _retiring.cancel_until_gone(username, alloc.job_id)


def _close_terminal_workloads(username: str, *, reason: str) -> None:
    """Stop the allocation clock (the terminal WorkloadSession rows).
    Idempotent: the idle reaper's own reason, written first, is kept."""
    try:
        from ..workload_sessions import close_workloads_for_username

        close_workloads_for_username(username, workload="terminal", reason=reason)
    except Exception:
        logger.exception("could not close terminal workload record")


def stop_all_allocations(broker):
    """Stop all allocations and shells during broker shutdown."""
    with broker.lock:
        for shell in list(broker.shells.values()):
            shell.close()
        broker.shells.clear()
        broker.shell_index.clear()
        allocs = list(broker.allocations.values())
        broker.allocations.clear()
        broker.alloc_index.clear()

    for alloc in allocs:
        alloc.stop()


# EOF
