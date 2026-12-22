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
  ``SCITEX_HUB_WORKSPACE_START_TIMEOUT_SECONDS`` and run there. A Workspace
  starts on the shared image only (``current_allocation_image``), so a
  project pinned to another version cannot start one.
* **Running on another image, or with no image record:** fail; a busy
  Workspace is never restarted for a run.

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
    #: ``(account, project)``: the Workspace page's start (``request_start``);
    #: may raise ``gate.Refused`` (the account's plan refused it).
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


def _matching_job(username: str, image: dict, parts: Parts, say: _Say) -> str:
    """The running Workspace's job, when it runs the project's image."""
    jobs = parts.find_jobs(username)
    if not jobs:
        raise WorkspaceUnavailable(say.no_job(), say.restart(), say.url)
    job_id = jobs[0]
    running = parts.recorded_image(job_id)
    needed = image.get("id") or _id(image["path"])
    startable = parts.startable_image()
    restart = (
        say.restart_on(needed)
        if _same(image["path"], startable)
        else _choose_version(_id(startable))
    )
    if running is None:
        raise WorkspaceUnavailable(
            _("The SciTeX Workspace was started before image recording; restart it."),
            restart,
            say.url,
        )
    if not _same(running, image["path"]):
        raise WorkspaceUnavailable(
            _("SciTeX Workspace runs %(running)s; this project needs %(needed)s.")
            % {"running": _id(running), "needed": needed},
            restart,
            say.url,
        )
    return job_id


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
    """The job of *owner*'s SciTeX Workspace running ``image``; started if stopped.

    *owner* is a ``workspace_owner.Owner`` (a ``User`` means that person's
    own Workspace); *caller* the person the run is for (default: the owner's
    account). *image* is ``agent_environment.project_image``'s answer for the
    project. *on_progress* gets :func:`starting_label` once, when a start
    begins. A start is billed to the owner's account (``request_start``);
    a refusal of its plan names the payer (``workspace_owner.payer_refused``).
    Raises :class:`WorkspaceUnavailable` with the reason for every case in
    which the run cannot happen there; nothing runs anywhere else.
    """
    from apps.infra.spend_app.services import gate

    from .workspace_owner import payer_refused

    owner = _owner(owner)
    account = owner.account
    caller = caller if caller is not None else account
    say = _Say(owner, caller)
    parts = parts or Parts()
    state = parts.status(account)
    if state.get("state") == "running":
        return _matching_job(account.username, image, parts, say)
    if state.get("state") not in ("starting", "resuming"):
        startable = parts.startable_image()
        if not _same(image["path"], startable):
            raise _not_startable(image.get("id") or _id(image["path"]), _id(startable))
        if on_progress is not None:
            on_progress(starting_label(owner, caller))
        try:
            parts.start(account, project)
        except gate.Refused as refused:
            raise payer_refused(owner, caller, refused) from refused
    elif on_progress is not None:
        on_progress(starting_label(owner, caller))
    limit = start_timeout_seconds()
    deadline = parts.clock() + limit
    while parts.clock() < deadline:
        parts.sleep(POLL_SECONDS)
        state = parts.status(account)
        if state.get("state") == "running":
            return _matching_job(account.username, image, parts, say)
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
