"""The signed-in user's computing environment, for the Workspace page.

The environment is the per-user allocation the project terminal runs in: one
SLURM job under the user's own compute uid, running the SciTeX Apptainer
image, with the user's projects mounted. The terminal broker owns it; this
module asks the broker over its local socket (``_environment`` handlers).

Every function takes the Django ``User`` and sends only that user's name, so
a request can never act on another user's environment. Failures raise
:class:`EnvironmentUnavailable`, whose ``user_message`` is fixed wording: the
broker's own error (SLURM, host paths) is logged, never shown.
"""

from __future__ import annotations

import json
import logging
import socket
import struct
import time
from pathlib import Path

from django.utils.translation import gettext as _

logger = logging.getLogger(__name__)

SOCKET_PATH = "/tmp/scitex-terminal-broker.sock"  # the broker's default
TIMEOUT_SECONDS = 15


def _socket_path() -> str:
    from django.conf import settings

    return getattr(settings, "SCITEX_HUB_TERMINAL_BROKER_SOCKET", SOCKET_PATH)


class EnvironmentUnavailable(Exception):
    """The environment could not be reached or changed; show ``user_message``."""

    def __init__(self, user_message: str, detail: str = ""):
        super().__init__(detail or user_message)
        self.user_message = user_message


def _ask(action: str, username: str, socket_path: str = "", **extra) -> dict:
    socket_path = socket_path or _socket_path()
    payload = json.dumps({"action": action, "username": username, **extra}).encode()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(TIMEOUT_SECONDS)
            sock.connect(socket_path)
            sock.sendall(struct.pack(">I", len(payload)) + payload)
            header = _read_exact(sock, 4)
            (length,) = struct.unpack(">I", header)
            answer = json.loads(_read_exact(sock, length).decode("utf-8"))
    except (OSError, ValueError) as exc:
        logger.error("Workspace %s: broker unreachable: %s", action, exc)
        raise EnvironmentUnavailable(
            _(
                "The SciTeX Workspace service is not available right now. "
                "Please try again in a few minutes."
            ),
            detail=str(exc),
        ) from exc
    if answer.get("status") != "ok":
        logger.error("Workspace %s refused by broker: %s", action, answer.get("error"))
        raise EnvironmentUnavailable(
            _("Your SciTeX Workspace could not be changed. Please try again shortly."),
            detail=str(answer.get("error", "")),
        )
    return answer


def _read_exact(sock: socket.socket, size: int) -> bytes:
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ValueError("broker closed the connection")
        data += chunk
    return data


def status(user, socket_path: str = "") -> dict:
    """``{"state": "stopped"|"starting"|"running", ...}`` for ``user``.

    A start that failed in the background comes back as ``stopped`` with
    ``failed=True`` and the broker's ``reason`` (logged too). The pages show
    their own fixed wording; a run that started the Workspace itself
    (``console_app.services.user_workspace``) shows the reason as it is
    (operator 2026-12-22: "failure is failure")."""
    answer = _ask("env_status", user.username, socket_path)
    reason = answer.pop("last_error", "")
    if reason and answer.get("state") == "stopped":
        logger.warning("Workspace start failed in the background: %s", reason)
        answer["failed"] = True
        answer["reason"] = reason
    if "idle_seconds" in answer:  # the broker counts its terminals only
        from apps.workspace.console_app.services.workspace_activity import (
            last_activity,
        )

        since_run = int(max(0.0, time.time() - last_activity(user.username)))
        answer["idle_seconds"] = min(answer["idle_seconds"], since_run)
    job_id = answer.pop("job_id", "")
    if job_id:
        from apps.workspace.console_app.services.workspace_image import (
            running_image_id,
        )

        answer["image_id"] = running_image_id(job_id)
    answer.pop("status", None)
    return answer


def request_start(user, project, socket_path: str = "") -> dict:
    """The one explicit start of ``user``'s Workspace (the page's Start, a run).

    ``user`` is the Workspace's account, and so its payer: a person, or an
    organisation's service account (``organizations_app.service_account``),
    whose plan pays for its organisation's projects (operator 1a, uid 3411).
    Starting is new billable compute, so the spend gate of opening a terminal
    comes first, keyed to that account (monthly cap, restricted account, no
    credit: ``spend_app.services.gate.Refused``); then :func:`start`
    (:class:`EnvironmentUnavailable`), and the start is recorded on the
    account's ``UserWorkspace``. ``project`` must belong to ``user``
    (:func:`workspace_homes`).
    """
    return _request(start, user, project, socket_path)


def request_restart(user, project, socket_path: str = "") -> dict:
    """:func:`request_start` when ``user``'s Workspace runs another image than
    ``project`` needs: an unused one is stopped and started on it.

    The spend gate comes before the stop, so a refusal stops nothing.
    ``{"state": "busy", "busy": <why>}``: it is in use and was left alone
    (``terminal_broker._environment._in_use``).
    """
    return _request(restart, user, project, socket_path)


def _request(begin, user, project, socket_path: str) -> dict:
    from apps.infra.spend_app.services.enforcement import require_terminal
    from apps.infra.workspace_app.models import UserWorkspace

    require_terminal(user)
    answer = begin(user, project, socket_path)
    if answer.get("state") != "busy":
        UserWorkspace.objects.get_or_create(user=user)[0].mark_started()
    return answer


def workspace_homes(user, project) -> tuple[Path, Path]:
    """``(home here, home on the compute nodes)`` of ``user``'s Workspace.

    A person's home is ``data/users/<user>``; an organisation's service
    account's is its organisation's ``data/organizations/<org>``. Either is
    mounted at ``/home/<username>``, so a project is at
    ``/home/<username>/proj/<slug>``. Raises ``PermissionError`` unless
    ``project`` belongs to that home: a person's own (not an
    organisation's) project, or the organisation's.
    """
    from apps.infra.organizations_app.service_account import organization_of
    from apps.workspace.console_app.services.user_data_access import OwnerHomes

    org = organization_of(user)
    if org is not None:
        if project.org_owner_id != org.pk:
            raise PermissionError("not the organisation's project")
        # The folder its projects are in (<orgs root>/<org>/proj/<slug>).
        homes = OwnerHomes.organisation(org.slug)
        return homes.hub, homes.compute
    if project.owner_id != user.id or project.org_owner_id is not None:
        raise PermissionError("not the project owner")
    homes = OwnerHomes.person(user.username)
    return homes.hub, homes.compute


def start(user, project, socket_path: str = "") -> dict:
    """Start (or resume) ``user``'s environment with ``project`` as its first
    project, on that project's image (:func:`start_message`)."""
    message = start_message(user, project)
    return _ask("env_start", user.username, socket_path, **message)


def restart(user, project, socket_path: str = "") -> dict:
    """:func:`start`, replacing an unused environment on another image."""
    message = start_message(user, project)
    return _ask("env_restart", user.username, socket_path, **message)


def start_message(user, project) -> dict:
    """What the broker is asked to start for ``project``: its image and paths
    as the compute nodes see them (``workspace_image.project_start_path``;
    the broker checks the image again). ``project`` must belong to ``user``
    (:func:`workspace_homes`). Raises :class:`EnvironmentUnavailable`, naming
    the version, when the project's image cannot be started."""
    from apps.workspace.console_app.services.console_switch import (
        ConsoleOff,
        require_console,
    )
    from apps.workspace.console_app.services.user_workspace import (
        WorkspaceUnavailable,
    )
    from apps.workspace.console_app.services.workspace_image import (
        project_start_path,
    )
    from apps.workspace.console_app.views.terminal._runtime_preflight import (
        TerminalConfigurationError,
        validate_terminal_host_paths,
    )
    from apps.workspace.console_app.views.terminal.config import (
        SLURM_CONTAINER_PATH,
    )
    from apps.workspace.console_app.views.terminal.execution import (
        ContainerNotFoundError,
        require_base_container,
    )
    from apps.workspace.console_app.views.terminal.workspace import (
        ensure_workspace_sync,
    )

    home, slurm_user_dir = workspace_homes(user, project)
    username, slug = user.username, project.slug
    try:
        require_console()
    except ConsoleOff as exc:
        logger.warning("Workspace start refused: %s", exc)
        raise EnvironmentUnavailable(
            _(
                "This server does not offer SciTeX Workspaces yet. "
                "Your files are safe and all other pages work."
            ),
            detail=str(exc),
        ) from exc
    try:
        validate_terminal_host_paths(SLURM_CONTAINER_PATH, str(slurm_user_dir.parent))
        ensure_workspace_sync(home, username, slug)
        container_path = project_start_path(home / "proj" / slug, username=username)
        if container_path == SLURM_CONTAINER_PATH:  # any other was found on disk
            require_base_container()
    except WorkspaceUnavailable as exc:
        raise EnvironmentUnavailable(exc.message) from exc
    except (TerminalConfigurationError, ContainerNotFoundError, OSError) as exc:
        logger.error("Workspace start refused before the broker: %s", exc)
        raise EnvironmentUnavailable(
            _(
                "Workspaces are not available on this server right now. "
                "Your files are safe; please try again later."
            ),
            detail=str(exc),
        ) from exc
    return {
        "project_slug": slug,
        "container_path": container_path,
        "user_data_dir": str(slurm_user_dir),
        "project_dir": str(slurm_user_dir / "proj" / slug),
    }


def stop(user, socket_path: str = "") -> dict:
    return _ask("env_stop", user.username, socket_path)


def delete(user, socket_path: str = "") -> dict:
    return _ask("env_delete", user.username, socket_path)


def release_by_username(username: str, socket_path: str = "") -> str:
    """Account deletion: release everything ``username`` holds, even when the
    broker is down (its jobs are then cancelled here, by their job name)."""
    import subprocess

    from apps.workspace.console_app.services.terminal_broker.slurm_health import (
        find_existing_jobs,
    )

    try:
        _ask("env_delete", username, socket_path)
        via = "broker"
    except EnvironmentUnavailable:
        via = "no broker"
    left = find_existing_jobs(username)
    for job_id in left:
        subprocess.run(["scancel", job_id], capture_output=True, timeout=10)
    return f"{via}; {len(left)} job(s) cancelled directly"


# EOF
