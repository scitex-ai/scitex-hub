"""Legacy session handlers for the terminal broker.

These functions implement the original 1-srun-per-tab spawn pattern.
They receive the broker instance as the first argument.
"""

import logging
import os
import signal
import socket
import threading
import uuid
from pathlib import Path

from ._handler_utils import respawn_pty, send_state
from ._start_intent import legacy_session_live, start_requested, stopped_answer
from .session import MAX_RESPAWNS, SessionState, TerminalSession

logger = logging.getLogger(__name__)


def make_exit_callback(broker, client: socket.socket):
    """Create exit callback for session auto-respawn."""

    def on_exit(pty_id):
        with broker.lock:
            session = broker.sessions.get(pty_id)
        if not session or session.state != SessionState.RUNNING:
            return

        session.cleanup_fd()
        session.state = SessionState.EXITED
        send_state(broker, client, pty_id, "exited")

        # Intentional exit (ran >10s): reset counter so user never gets stuck
        import time

        if session.last_spawn_time and (time.time() - session.last_spawn_time > 10):
            session.spawn_count = 0

        if session.spawn_count < MAX_RESPAWNS:
            backoff = (
                0.5
                if session.spawn_count == 0
                else min(2 ** (session.spawn_count - 1), 4)
            )
            logger.info(
                f"PTY {pty_id[:8]}: scheduling respawn in {backoff}s "
                f"(attempt {session.spawn_count + 1}/{MAX_RESPAWNS})"
            )
            timer = threading.Timer(
                backoff, _respawn_session, args=(broker, pty_id, client)
            )
            timer.daemon = True
            timer.start()
        else:
            session.state = SessionState.DEAD
            send_state(broker, client, pty_id, "dead")
            logger.warning(f"PTY {pty_id[:8]}: max respawns reached, marking DEAD")

    return on_exit


def _respawn_session(broker, pty_id: str, client: socket.socket):
    """Respawn a session after exit."""
    with broker.lock:
        session = broker.sessions.get(pty_id)
    if not session or session.state == SessionState.DEAD:
        return
    respawn_pty(broker, session, client, make_exit_callback)


def handle_spawn_legacy(broker, msg: dict, client: socket.socket) -> dict:
    """Legacy spawn: one srun per tab. Reattaches if session exists."""
    username = msg["username"]
    screen_session = msg.get("screen_session", "scitex-0")
    key = (username, screen_session)

    # Resolve model provider SERVER-SIDE (registry validation + API-key
    # lookup) before any PTY work. Fail-loud; error text never contains
    # the key value. See services.terminal_provider.
    from apps.workspace.console_app.services.terminal_provider import (
        TerminalProviderError,
        resolve_spawn_provider,
    )

    try:
        provider, provider_env = resolve_spawn_provider(msg)
    except TerminalProviderError as exc:
        logger.warning(
            "Legacy spawn rejected for %s: provider %r invalid or unusable",
            username,
            msg.get("provider"),
        )
        return {"status": "error", "error": str(exc)}

    # A tab that connects attaches to a running terminal; a new srun (a new
    # billed job) needs the user's explicit start or another live terminal.
    may_start = start_requested(msg) or legacy_session_live(broker, username)

    with broker.lock:
        existing_id = broker.session_index.get(key)
        existing = broker.sessions.get(existing_id) if existing_id else None

        if existing:
            if existing.state == SessionState.RUNNING and existing.fd is not None:
                # Env cannot change on a live PTY — reattaching with a
                # DIFFERENT provider would silently keep the old backend.
                running_provider = getattr(existing, "provider", provider)
                if running_provider != provider:
                    return {
                        "status": "error",
                        "error": (
                            f"Terminal session '{screen_session}' is "
                            f"already running with provider "
                            f"'{running_provider}'. Open a new terminal "
                            f"tab to use '{provider}'."
                        ),
                    }
                # Replay scrollback before starting live output
                import base64

                scrollback = existing.get_scrollback()
                if scrollback:
                    broker._send_message(
                        client,
                        {
                            "action": "output",
                            "session_id": existing_id,
                            "data": base64.b64encode(scrollback).decode("ascii"),
                        },
                    )
                existing.client_socket = client
                logger.info(f"PTY {existing_id[:8]}: reattaching client")

                existing.on_exit_callback = make_exit_callback(broker, client)
                existing.start_reader(broker._make_output_callback(client))

                if existing.pid and existing.pid > 0:
                    try:
                        os.kill(existing.pid, signal.SIGWINCH)
                    except ProcessLookupError:
                        pass

                return {"status": "ok", "session_id": existing_id}

            elif not may_start:
                return stopped_answer()
            elif existing.state in (SessionState.EXITED, SessionState.DEAD):
                existing.spawn_count = 0
                existing.client_socket = client
                if existing.respawn():
                    existing.on_exit_callback = make_exit_callback(broker, client)
                    existing.start_reader(broker._make_output_callback(client))
                    logger.info(f"PTY {existing_id[:8]}: respawned on reattach")
                    return {"status": "ok", "session_id": existing_id}
                else:
                    broker.sessions.pop(existing_id, None)
                    broker.session_index.pop(key, None)

    # No existing session — spawn new one (only on an explicit start)
    if not may_start:
        return stopped_answer()
    from ..workspace_image import ImageRefused, admit

    try:
        image = admit(username, msg.get("container_path", ""))
    except ImageRefused as exc:
        return {"status": "error", "error": str(exc)}
    session_id = str(uuid.uuid4())
    try:
        session = TerminalSession(
            session_id=session_id,
            username=username,
            user_data_dir=Path(msg["user_data_dir"]),
            project_dir=Path(msg["project_dir"]),
            container_path=image.node,
            project_slug=msg["project_slug"],
            screen_session=screen_session,
            provider=provider,
            provider_env=provider_env,
        )
        session.client_socket = client

        if not session.spawn():
            return {"status": "error", "error": "Failed to spawn PTY"}

        session.on_exit_callback = make_exit_callback(broker, client)
        session.start_reader(broker._make_output_callback(client))

        with broker.lock:
            broker.sessions[session_id] = session
            broker.session_index[key] = session_id

        return {"status": "ok", "session_id": session_id}

    except Exception as e:
        logger.error(f"Spawn error: {e}")
        return {"status": "error", "error": str(e)}


def handle_restart_legacy(broker, msg: dict, client: socket.socket) -> dict:
    """Handle explicit restart request from user."""
    session_id = msg.get("session_id")
    with broker.lock:
        session = broker.sessions.get(session_id)

    if not session:
        return {"status": "error", "error": "Session not found"}

    session.spawn_count = 0
    session.cleanup_fd()
    session.client_socket = client

    if respawn_pty(broker, session, client, make_exit_callback):
        return {"status": "ok", "session_id": session_id}
    return {"status": "error", "error": "Respawn failed"}


# EOF
