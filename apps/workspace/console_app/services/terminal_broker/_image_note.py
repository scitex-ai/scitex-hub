"""The line a terminal shows when it runs on another image than its project's.

One account has one Workspace, so a terminal opened for a project attaches to
the running one whatever its image; it says so instead of leaving the user to
find out. In the page's language (the spawn message's ``language``).
"""

from __future__ import annotations

import base64
import logging
import threading

from ._paths import broker_user_data_root

logger = logging.getLogger(__name__)


def image_note(broker, shell, msg: dict) -> str:
    """The line for *shell* opened by *msg*, or ``""``. Never raises: the
    terminal works without it."""
    from django.db import close_old_connections

    from config.data_roots import owner_folder

    from ..workspace_image import terminal_note

    try:
        with broker.lock:
            alloc = broker.allocations.get(shell.allocation_id)
        if alloc is None or not alloc.job_id:
            return ""
        home = owner_folder(broker_user_data_root(), msg["username"])
        return terminal_note(
            alloc.job_id,
            home / "proj" / msg["project_slug"],
            username=msg["username"],
            language=str(msg.get("language") or ""),
        )
    except Exception:
        logger.exception("could not compare a terminal's image with its project's")
        return ""
    finally:
        close_old_connections()


def send_note(broker, client, shell_id: str, note: str) -> None:
    if not note:
        return
    data = base64.b64encode(f"\r\n\x1b[1;33m{note}\x1b[0m\r\n".encode())
    try:
        broker._send_message(
            client,
            {"action": "output", "session_id": shell_id, "data": data.decode("ascii")},
        )
    except OSError:
        pass  # the page left


def say_image_soon(broker, client, shell, msg: dict) -> None:
    """Send the line from a thread: the caller holds ``broker.lock``."""

    def _say():
        send_note(broker, client, shell.pty_id, image_note(broker, shell, msg))

    threading.Thread(target=_say, daemon=True, name="image-note").start()


# EOF
