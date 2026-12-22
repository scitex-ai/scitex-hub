"""Where a project's SciTeX tools run: the OWNER's SciTeX Workspace, nowhere else.

Operator ruling (2026-12-22, uid 3403): "no stopgaps, no odd fallbacks; can't
is can't, failure is failure". Design:
``GITIGNORED/design-workspace-per-owner-no-fallback.md``.

The SciTeX Workspace（作業環境）is an account's own Apptainer instance, running
in one SLURM allocation (``terminal_broker``; the Workspace page starts and
stops a person's). The pane's container tools, their catalogue refresh and
Writer's full compile run ONLY in the Workspace of the project's owner
(:mod:`.workspace_owner`): a person's for their projects and their
collaborators' calls, an organisation's (its service account's) for its
projects and its members' calls. The caller first passes the Hub's project
permission check; the owner's plan pays. On the project's image
(``agent_environment.project_image``):

* **Running on the project's image** (the image recorded when the allocation
  started, ``apptainer_runner.recorded_allocation_image``): run there.
* **Not running:** start it the way the Workspace page does
  (``workspace_app.services.environment.request_start``: the spend gate, then
  the broker's ``env_start``), say so (``on_progress``), wait up to
  ``SCITEX_HUB_WORKSPACE_START_TIMEOUT_SECONDS`` and run there. It starts on
  the project's image as the compute nodes see it
  (``workspace_image.node_path``); one they are not known to have fails.
* **Running on another image, or with no image record:** an account has one
  Workspace, so an unused one is restarted on the project's image, and says
  so (``on_progress``). One in use (a terminal connected or used within 5
  minutes, a run within the last minute, a compute job, any program but a
  shell at its prompt, still starting) is never stopped: the run fails,
  naming both images and what to do. The broker decides
  (``terminal_broker._environment._in_use``).

Every failure is one :class:`WorkspaceUnavailable` carrying the reason, the
one action that fixes it and where to take it (the caller's own Workspace
page; for another owner's Workspace, who can act, never the caller's page).

Nothing runs on the Hub server: a remote (SSHFS) project, whose mount is on
this host only, fails with "remote projects can't run tools yet".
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


def starting_label(owner=None, caller=None) -> str:
    """The step line shown while the owner's Workspace starts."""
    from .workspace_owner import starting_label as label

    return label(owner, caller)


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
    """``request_start``: the spend gate keyed to *user* (the Workspace's
    account, its payer), then the broker. ``gate.Refused`` is raised as it is;
    :func:`ensure_workspace` names the payer (``workspace_owner.payer_refused``)."""
    from apps.infra.workspace_app.services import environment

    try:
        environment.request_start(user, project)
    except environment.EnvironmentUnavailable as exc:
        raise WorkspaceUnavailable(exc.user_message, url=workspace_url()) from exc


def _restart(user, project) -> dict:
    """``request_restart``: the same gate, then an unused Workspace starts anew
    on the project's image; ``busy`` says why it was left alone, if it was."""
    from apps.infra.workspace_app.services import environment

    try:
        return environment.request_restart(user, project)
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


def _node_path(image: str, username: str) -> Optional[str]:
    from .workspace_image import node_path

    return node_path(image, username=username)


@dataclasses.dataclass(frozen=True)
class Parts:
    """How the Workspace is read and started; each part replaceable (tests)."""

    #: ``user -> {"state", "failed", "reason", ...}`` (``environment.status``).
    status: Callable = _status
    #: ``(account, project)``: the Workspace page's start (``request_start``);
    #: may raise ``gate.Refused`` (the account's plan refused it).
    start: Callable = _start
    #: ``(account, project) -> {"busy": why, ...}``: the restart on the
    #: project's image; may raise ``gate.Refused`` too.
    restart: Callable = _restart
    #: ``username -> [job_id, ...]``: the user's allocation jobs (squeue).
    find_jobs: Callable = _find_jobs
    #: ``job_id -> path | None``: the image recorded at the job's start.
    recorded_image: Callable = _recorded_image
    #: ``(image path, username) -> path | None``: where the compute nodes
    #: have an image; ``None``: a Workspace cannot start on it.
    node_path: Callable = _node_path
    sleep: Callable = time.sleep
    clock: Callable = time.monotonic


def _same(a, b) -> bool:
    from .workspace_image import canonical

    return canonical(a) == canonical(b)


def _id(path) -> str:
    from apps.infra.project_app.services.agent_environment import version_name

    return version_name(path) or "unversioned"


def _needed(image: dict) -> str:
    return image.get("id") or _id(image["path"])


def not_startable(image: dict) -> WorkspaceUnavailable:
    """No Workspace can start on *image*: this server does not say where the
    compute nodes have its kept versions, so only the shared one can."""
    from apps.infra.project_app.services.agent_environment import shared_image

    logger.error(
        "No compute node path for image %s (SCITEX_HUB_SLURM_IMAGE_VERSIONS_DIR)",
        image["path"],
    )
    current = _id(shared_image())
    return WorkspaceUnavailable(
        _("A SciTeX Workspace starts on %(current)s only; this project needs "
          "%(needed)s.") % {"current": current, "needed": _needed(image)},
        _("Choose %(current)s for this project in its Settings, under Environment.")
        % {"current": current},
    )  # fmt: skip


def _use(use: dict) -> str:
    """Why a Workspace is in use (``_environment._in_use``), in words."""
    if use["busy"] == "program":
        return _("a program is running in it: %(programs)s") % {
            "programs": ", ".join(use.get("programs") or [])[:80]
        }
    return {
        "terminal": _(
            "a terminal is connected to it or was used within the last 5 minutes"
        ),
        "unchecked": _("it could not be checked whether a program is running in it"),
        "job": _("a compute job is queued or running"),
        "starting": _("it is still starting"),
    }.get(use["busy"], _("it was started or used within the last minute"))


class _Say:
    """The failure wording of one owner's Workspace, for one caller.

    The caller's own Workspace keeps the words of the own-project run (and
    the Workspace page, where they can act). Another's (an organisation's,
    a collaborator's owner's) is named, and its fix is one the caller can
    take or name, never the caller's own Workspace page.
    """

    def __init__(self, owner, caller):
        self.own = owner is None or owner.serves(caller)
        self.owner = owner

    @property
    def url(self) -> str:
        return workspace_url() if self.own else ""

    def _of(self, own: str, other: str, **values) -> str:
        if self.own:
            return own % values if values else own
        return other % {"owner": self.owner.name, **values}

    def no_job(self) -> str:
        return self._of(_("Your SciTeX Workspace has no running job."),
                        _("%(owner)s's SciTeX Workspace has no running job."))  # fmt: skip

    def restart(self) -> str:
        if self.own:
            return _("Restart the Workspace.")
        if self.owner.organization is not None:
            return _(
                "%(owner)s's SciTeX Workspace restarts on its own once it stops "
                "when idle; try again then."
            ) % {"owner": self.owner.name}
        return _("%(owner)s can restart it on their Workspace page.") % {
            "owner": self.owner.name
        }

    def restart_on(self, needed: str) -> str:
        if self.own:
            return _("Restart the Workspace on %(needed)s.") % {"needed": needed}
        return self.restart()

    def in_use(self, use: dict, needed: str) -> str:
        """The fix of a Workspace left on another image because it is in use."""
        left = _("It is in use (%(why)s), so it was not restarted.") % {
            "why": _use(use)
        }
        if use["busy"] in ("run", "starting"):
            then = _("Try again in a minute: once unused, it restarts on %(needed)s.")
        elif self.own:
            then = _(
                "Stop it on the Workspace page, then run this again: it starts on "
                "%(needed)s."
            )
        else:
            return f"{left} {self.restart()}"
        return f"{left} {then % {'needed': needed}}"

    def not_started(self, reason: str) -> str:
        return self._of(_("Your SciTeX Workspace could not start: %(reason)s"),
                        _("%(owner)s's SciTeX Workspace could not start: %(reason)s"),
                        reason=reason)  # fmt: skip

    def start_again(self) -> str:
        if self.own:
            return _("Start it again on the Workspace page.")
        return _("Try again shortly.")

    def too_slow(self, seconds: int) -> str:
        return self._of(_("Your SciTeX Workspace did not start within %(seconds)d s."),
                        _("%(owner)s's SciTeX Workspace did not start within "
                          "%(seconds)d s."), seconds=seconds)  # fmt: skip


def _running_job(username: str, parts: Parts, say: _Say) -> tuple:
    """The running Workspace's job, and the image it is known to run or ``None``."""
    from .workspace_image import named_version

    jobs = parts.find_jobs(username)
    if not jobs:
        raise WorkspaceUnavailable(say.no_job(), say.restart(), say.url)
    return jobs[0], named_version(parts.recorded_image(jobs[0]))


def _mismatch(running, image: dict, fix: str, say: _Say) -> WorkspaceUnavailable:
    if running is None:
        reason = _(
            "The SciTeX Workspace was started before image recording; restart it."
        )
    else:
        reason = _("SciTeX Workspace runs %(running)s; this project needs %(needed)s.")
        reason %= {"running": _id(running), "needed": _needed(image)}
    return WorkspaceUnavailable(reason, fix, say.url)


def _owner(owner):
    from .workspace_owner import Owner

    return owner if isinstance(owner, Owner) else Owner.of_user(owner)


def ensure_workspace(
    owner,
    project,
    image: dict,
    *,
    caller=None,
    on_progress: Optional[Callable[[str], None]] = None,
    parts: Optional[Parts] = None,
) -> str:
    """The job of *owner*'s SciTeX Workspace running ``image``; started if
    stopped, restarted if it runs another image and is not in use.

    *owner* is a ``workspace_owner.Owner`` (a ``User`` means that person's
    own Workspace); *caller* the person the run is for (default: the owner's
    account). *image* is ``agent_environment.project_image``'s answer for the
    project. *on_progress* gets :func:`starting_label`, or
    ``workspace_owner.restarting_label``, once, when a start
    begins. A start is billed to the owner's account (``request_start``);
    a refusal of its plan names the payer (``workspace_owner.payer_refused``).
    Raises :class:`WorkspaceUnavailable` with the reason for every case in
    which the run cannot happen there; nothing runs anywhere else.
    """
    from apps.infra.spend_app.services import gate

    from .workspace_owner import payer_refused, restarting_label

    owner = _owner(owner)
    account = owner.account
    caller = caller if caller is not None else account
    say = _Say(owner, caller)
    parts = parts or Parts()
    needed = _needed(image)
    tell = on_progress or (lambda label: None)

    def right(running) -> bool:
        return running is not None and _same(running, image["path"])

    def begin(start: Callable):
        try:
            return start(account, project)
        except gate.Refused as refused:
            raise payer_refused(owner, caller, refused) from refused

    state = parts.status(account)
    if state.get("state") == "running":
        job_id, running = _running_job(account.username, parts, say)
        if right(running):
            return job_id
        if parts.node_path(image["path"], account.username) is None:
            raise _mismatch(running, image, not_startable(image).fix, say)
        use = begin(parts.restart)
        if use.get("busy"):
            raise _mismatch(running, image, say.in_use(use, needed), say)
        ran = _id(running) if running else _("an unrecorded image")
        tell(restarting_label(owner, caller, needed, ran))
    else:
        starting = state.get("state") in ("starting", "resuming")
        if not starting and parts.node_path(image["path"], account.username) is None:
            raise not_startable(image)
        tell(starting_label(owner, caller))
        if not starting:
            begin(parts.start)
    limit = start_timeout_seconds()
    deadline = parts.clock() + limit
    while parts.clock() < deadline:
        parts.sleep(POLL_SECONDS)
        state = parts.status(account)
        if state.get("state") == "running":
            job_id, running = _running_job(account.username, parts, say)
            if right(running):
                return job_id
            raise _mismatch(running, image, say.restart_on(needed), say)
        if state.get("state") == "stopped":
            reason = state.get("reason") or _("it was stopped while starting.")
            raise WorkspaceUnavailable(
                say.not_started(reason), say.start_again(), say.url
            )
    raise WorkspaceUnavailable(
        say.too_slow(limit),
        _("It may still be starting; try again shortly."),
        say.url,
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
    """Run *inner_cmd* for *user* in *project*'s owner's Workspace; the runner's result.

    In order, each a :class:`WorkspaceUnavailable` when it fails, and then
    nothing runs anywhere:

    1. *user* passes the Hub's project permission check
       (``workspace_owner.require_access``);
    2. *project_dir* is the project's folder in its owner's home, which the
       Workspace mounts (``workspace_owner.require_in_home``; a remote
       project's mount is not);
    3. the owner (``workspace_owner.owner_of``: the person, or the
       organisation's service account, created on first need);
    4. the owner's Workspace on the project's image (:func:`ensure_workspace`,
       or *workspace* with its signature), started and billed to the owner
       when stopped.

    The result's ``ran_on`` says where and for whom; the log says it too.
    *runner* has ``run_in_user_allocation``'s signature and is given the
    owner's username (the Workspace's instance) and its job. A run that failed
    because the Workspace was stopped under it says so in ``error``
    (``workspace_activity.stopped_since``).
    """
    from django.utils import timezone

    from . import workspace_activity, workspace_owner

    workspace_owner.require_access(user, project)
    workspace_owner.require_in_home(project, Path(project_dir))
    owner = workspace_owner.owner_of(project)
    job_id = (workspace or ensure_workspace)(
        owner, project, image, caller=user, on_progress=on_progress
    )
    ran_on = workspace_owner.ran_note(owner, user, job_id)
    logger.info(
        "SciTeX tools of project %s for %s: %s", project.pk, user.username, ran_on
    )
    began = timezone.now()
    result = (runner or default_runner())(
        owner.username,
        inner_cmd,
        Path(project_dir),
        timeout=timeout,
        log_callback=log_callback,
        job_id=job_id,
        container_path=image["path"],
    )
    result = dict(result)
    result["ran_on"] = ran_on
    if result.get("success") is False:
        stopped = workspace_activity.stopped_since(job_id, began)
        if stopped:
            result["error"] = stopped
    return result


# EOF
