"""Where a project's SciTeX tools run: the owner's SciTeX Workspace, nowhere else.

Operator ruling (2026-12-22, uid 3403): "no stopgaps, no odd fallbacks; can't
is can't, failure is failure". Design:
``GITIGNORED/design-workspace-per-owner-no-fallback.md``.

The SciTeX Workspace（作業環境）is the user's own Apptainer instance, running in
one SLURM allocation (``terminal_broker``; the Workspace page starts and stops
it). For a project in the caller's own home (``file_changes.in_user_home``)
the pane's container tools, their catalogue refresh and Writer's full compile
run ONLY there, on the project's image (``agent_environment.project_image``):

* **Running on the project's image** (the image recorded when the allocation
  started, ``apptainer_runner.recorded_allocation_image``): run there.
* **Not running:** start it the way the Workspace page does
  (``workspace_app.services.environment.request_start``: the spend gate, then
  the broker's ``env_start``), say so (``on_progress``), wait up to
  ``SCITEX_HUB_WORKSPACE_START_TIMEOUT_SECONDS`` and run there. A Workspace
  starts on the shared image only (``current_allocation_image``), so a
  project pinned to another version cannot start one.
* **Running on another image, or with no image record:** fail; a busy
  Workspace is never restarted for a run.

Every failure is one :class:`WorkspaceUnavailable` carrying the reason, the
one action that fixes it and the Workspace page.

Organisation, collaborator and remote projects have no Workspace yet (the
org/owner Workspace is a later step of the design). They still run on the
Hub server (``apptainer_runner.build_apptainer_exec_cmd``), and every result
and log says so (:func:`hub_server_note`). THIS IS THE REMAINING STOPGAP.
"""

from __future__ import annotations

import dataclasses
import logging
import time
from pathlib import Path
from typing import Callable, Optional

from django.utils.translation import gettext as _

logger = logging.getLogger(__name__)

#: How long a run waits for a Workspace it started, when the setting is unset.
DEFAULT_START_TIMEOUT_SECONDS = 300
#: How often the Workspace's state is read while it starts.
POLL_SECONDS = 3.0


class WorkspaceUnavailable(Exception):
    """A project's tools cannot run in its SciTeX Workspace; nothing else runs.

    ``reason`` says what is wrong, ``fix`` the one action that fixes it,
    ``url`` where to take it (the Workspace page, or "").
    """

    def __init__(self, reason: str, fix: str = "", url: str = ""):
        self.reason, self.fix, self.url = str(reason), str(fix), str(url)
        super().__init__(self.message)

    @property
    def message(self) -> str:
        """The one text shown: reason, fix and the page, in that order."""
        return " ".join(part for part in (self.reason, self.fix, self.url) if part)

    def as_result(self) -> dict:
        """The keys a tool result carries for this failure."""
        return {"error": self.message, "reason": self.reason, "fix": self.fix,
                "url": self.url}  # fmt: skip


def workspace_url() -> str:
    """The Workspace page (Start / Stop / Restart)."""
    from django.urls import reverse

    return reverse("workspace_app:dashboard")


def starting_label() -> str:
    """The step line shown while a Workspace starts."""
    return _("Starting SciTeX Workspace…")


def workspace_note(job_id: str) -> str:
    """Where an own project's run ran."""
    return _("ran in your SciTeX Workspace (job %(job)s)") % {"job": job_id}


def hub_server_note() -> str:
    """Where a project without a Workspace ran (the stopgap, said every time)."""
    return _(
        "ran on the Hub server (organisation and shared projects don't have a "
        "SciTeX Workspace yet)"
    )


def start_timeout_seconds() -> int:
    """``SCITEX_HUB_WORKSPACE_START_TIMEOUT_SECONDS`` (default 300)."""
    from django.conf import settings

    try:
        value = int(getattr(settings, "SCITEX_HUB_WORKSPACE_START_TIMEOUT_SECONDS", 0))
    except (TypeError, ValueError):
        value = 0
    return value if value > 0 else DEFAULT_START_TIMEOUT_SECONDS


# --- the Workspace's parts ---------------------------------------------------


def _status(user) -> dict:
    from apps.infra.workspace_app.services import environment

    try:
        return environment.status(user)
    except environment.EnvironmentUnavailable as exc:
        raise WorkspaceUnavailable(exc.user_message, url=workspace_url()) from exc


def _start(user, project) -> None:
    from apps.infra.spend_app.services import gate
    from apps.infra.workspace_app.services import environment

    try:
        environment.request_start(user, project)
    except gate.Refused as refused:
        raise WorkspaceUnavailable(refused.message, url=workspace_url()) from refused
    except environment.EnvironmentUnavailable as exc:
        raise WorkspaceUnavailable(exc.user_message, url=workspace_url()) from exc


def _find_jobs(username: str) -> list:
    from apps.workspace.console_app.services.terminal_broker.allocation import (
        Allocation,
    )

    return Allocation.find_existing_jobs(username)


def _recorded_image(job_id: str) -> Optional[str]:
    from .apptainer_runner import recorded_allocation_image

    return recorded_allocation_image(job_id)


def _startable_image() -> str:
    from .apptainer_runner import current_allocation_image

    return current_allocation_image()


@dataclasses.dataclass(frozen=True)
class Parts:
    """How the Workspace is read and started; each part replaceable (tests)."""

    #: ``user -> {"state", "failed", "reason", ...}`` (``environment.status``).
    status: Callable = _status
    #: ``(user, project)``: the Workspace page's start (``request_start``).
    start: Callable = _start
    #: ``username -> [job_id, ...]``: the user's allocation jobs (squeue).
    find_jobs: Callable = _find_jobs
    #: ``job_id -> path | None``: the image recorded at the job's start.
    recorded_image: Callable = _recorded_image
    #: ``() -> path``: the image a Workspace started now runs.
    startable_image: Callable = _startable_image
    sleep: Callable = time.sleep
    clock: Callable = time.monotonic


def _same(a, b) -> bool:
    return Path(str(a)).resolve() == Path(str(b)).resolve()


def _id(path) -> str:
    from apps.infra.project_app.services.agent_environment import image_id

    return image_id(path)


def _choose_version(startable: str) -> str:
    """The fix when the project's image is not the one a Workspace starts on.

    There is no version switch in the UI yet; the record is the project's
    ``.scitex/agent/tools.yaml`` (``agent_environment.record_environment``).
    """
    return _(
        "Choose %(current)s for this project in .scitex/agent/tools.yaml "
        "(container: version)."
    ) % {"current": startable}


def _not_startable(needed: str, startable: str) -> WorkspaceUnavailable:
    return WorkspaceUnavailable(
        _("A SciTeX Workspace starts on %(current)s only; this project needs "
          "%(needed)s.") % {"current": startable, "needed": needed},
        _choose_version(startable),
    )  # fmt: skip


def _matching_job(username: str, image: dict, parts: Parts) -> str:
    """The running Workspace's job, when it runs the project's image."""
    jobs = parts.find_jobs(username)
    if not jobs:
        raise WorkspaceUnavailable(
            _("Your SciTeX Workspace has no running job."),
            _("Restart the Workspace."),
            workspace_url(),
        )
    job_id = jobs[0]
    running = parts.recorded_image(job_id)
    needed = image.get("id") or _id(image["path"])
    startable = parts.startable_image()
    restart = (
        _("Restart the Workspace on %(needed)s.") % {"needed": needed}
        if _same(image["path"], startable)
        else _choose_version(_id(startable))
    )
    if running is None:
        raise WorkspaceUnavailable(
            _("The SciTeX Workspace was started before image recording; restart it."),
            restart,
            workspace_url(),
        )
    if not _same(running, image["path"]):
        raise WorkspaceUnavailable(
            _("SciTeX Workspace runs %(running)s; this project needs %(needed)s.")
            % {"running": _id(running), "needed": needed},
            restart,
            workspace_url(),
        )
    return job_id


def ensure_workspace(
    user,
    project,
    image: dict,
    *,
    on_progress: Optional[Callable[[str], None]] = None,
    parts: Optional[Parts] = None,
) -> str:
    """The job of ``user``'s SciTeX Workspace running ``image``; started if stopped.

    *image* is ``agent_environment.project_image``'s answer for the project.
    *on_progress* gets :func:`starting_label` once, when a start begins.
    Raises :class:`WorkspaceUnavailable` with the reason for every case in
    which the run cannot happen there; nothing runs anywhere else.
    """
    parts = parts or Parts()
    state = parts.status(user)
    if state.get("state") == "running":
        return _matching_job(user.username, image, parts)
    if state.get("state") not in ("starting", "resuming"):
        startable = parts.startable_image()
        if not _same(image["path"], startable):
            raise _not_startable(image.get("id") or _id(image["path"]), _id(startable))
        if on_progress is not None:
            on_progress(starting_label())
        parts.start(user, project)
    elif on_progress is not None:
        on_progress(starting_label())
    limit = start_timeout_seconds()
    deadline = parts.clock() + limit
    while parts.clock() < deadline:
        parts.sleep(POLL_SECONDS)
        state = parts.status(user)
        if state.get("state") == "running":
            return _matching_job(user.username, image, parts)
        if state.get("state") == "stopped":
            reason = state.get("reason") or _("it was stopped while starting.")
            raise WorkspaceUnavailable(
                _("Your SciTeX Workspace could not start: %(reason)s")
                % {"reason": reason},
                _("Start it again on the Workspace page."),
                workspace_url(),
            )
    raise WorkspaceUnavailable(
        _("Your SciTeX Workspace did not start within %(seconds)d s.")
        % {"seconds": limit},
        _("It may still be starting; try again shortly."),
        workspace_url(),
    )


# --- one run -----------------------------------------------------------------


def default_runner():
    from .apptainer_runner import run_in_user_allocation

    return run_in_user_allocation


def run_for_project(
    user,
    project,
    project_dir: Path,
    inner_cmd,
    *,
    image: dict,
    timeout: int,
    log_callback: Optional[Callable[[str], None]] = None,
    on_progress: Optional[Callable[[str], None]] = None,
    runner: Optional[Callable] = None,
    workspace: Optional[Callable] = None,
) -> dict:
    """Run *inner_cmd* for *project* where its tools run; the runner's result.

    An own project (``file_changes.in_user_home``): in the user's SciTeX
    Workspace (:func:`ensure_workspace`, or *workspace* with its signature),
    else :class:`WorkspaceUnavailable`. Any other project: on the Hub server.
    The result's ``ran_on`` says which; *log_callback* gets it first for the
    Hub server. *runner* has ``run_in_user_allocation``'s signature.
    """
    from apps.infra.project_app.services.file_changes import in_user_home

    runner = runner or default_runner()
    if in_user_home(project, user, Path(project_dir)):
        job_id = (workspace or ensure_workspace)(
            user, project, image, on_progress=on_progress
        )
        ran_on = workspace_note(job_id)
    else:
        # STOPGAP: organisation, collaborator and remote projects have no
        # SciTeX Workspace yet (the org/owner Workspace of
        # GITIGNORED/design-workspace-per-owner-no-fallback.md). They run on
        # the Hub server, and every result and log says so.
        job_id, ran_on = None, hub_server_note()
        if log_callback is not None:
            log_callback(f"[{ran_on}]")
    result = runner(
        user.username,
        inner_cmd,
        Path(project_dir),
        timeout=timeout,
        log_callback=log_callback,
        job_id=job_id,
        container_path=image["path"],
    )
    result = dict(result)
    result["ran_on"] = ran_on
    return result


# EOF
