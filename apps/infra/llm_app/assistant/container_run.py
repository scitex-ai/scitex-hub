"""How ONE SciTeX container tool of the pane runs (split from container_operations).

Where the container sees the project (:func:`container_project_dirs`), the
project's image (:func:`project_image_of`), the run itself through
``user_workspace.run_for_project`` (an own project ONLY in the user's SciTeX
Workspace, started first when stopped; any other on the Hub server, the
remaining stopgap), the Workspace start as a sub-step line (:class:`_Progress`)
and the result's shape: ``ok``/``error``, ``image``, ``ran_on``, ``steps``,
and for a :class:`~apps.workspace.console_app.services.user_workspace.WorkspaceUnavailable`
its ``reason``, ``fix`` and ``url``. ``container_operations`` re-exports every
public name here.
"""

from __future__ import annotations

import dataclasses
import time
from pathlib import Path
from typing import Callable

from .actions import ActionContext, ActionResult
from .container_catalogue import ToolSpec, image_label
from .container_client import call_command, content_of, first_text, parse_output

#: Where ``apptainer_runner.build_apptainer_exec_cmd`` binds the project.
HUB_SERVER_PROJECT_DIR = "/workspace"


def _default_project_root(project) -> Path | None:
    from apps.infra.project_app.services.file_changes import project_root

    return project_root(project)


def in_user_home(ctx: ActionContext, root: Path | None = None) -> bool:
    """Whether the selected project is in the user's home as their Workspace sees it.

    Only such a project runs in the user's SciTeX Workspace, whose instance
    mounts only the user's home; any other (a collaborator's, an
    organisation's, a remote one) has no Workspace yet and runs on the Hub
    server, which binds the project at ``/workspace``
    (``file_changes.in_user_home``, ``user_workspace.run_for_project``).
    """
    from apps.infra.project_app.services.file_changes import in_user_home as _in

    return _in(ctx.project, ctx.user, root)


def container_project_dirs(ctx: ActionContext, root: Path) -> list[str]:
    """Where the container sees the project.

    An own project runs only in the user's SciTeX Workspace, which mounts
    their home with each own project at ``/home/<user>/proj/<slug>``
    (``scitex_container.apptainer.build_exec_args``). Any other runs on the
    Hub server, which binds it at ``/workspace``
    (``apptainer_runner.build_apptainer_exec_cmd``).
    """
    if in_user_home(ctx, root):
        return [f"/home/{ctx.user.username}/proj/{ctx.project.slug}"]
    return [HUB_SERVER_PROJECT_DIR]


def project_image_of(ctx: ActionContext, root: Path) -> dict:
    """The image the project's tools run on (``agent_environment.project_image``).

    Raises ``user_workspace.WorkspaceUnavailable`` for a recorded version
    that is no longer kept.
    """
    from apps.infra.project_app.services.agent_environment import project_image

    return project_image(root, username=ctx.user.username)


@dataclasses.dataclass(frozen=True)
class Container:
    """How a container tool runs; each part replaceable (tests, local checks)."""

    #: ``run_in_user_allocation``'s signature; called with ``job_id``.
    runner: Callable | None = None
    #: ``project -> Path``: the project's directory on this host.
    project_root: Callable | None = None
    #: ``(ctx, root) -> [dir, ...]``: the project as the container sees it.
    project_dirs: Callable | None = None
    #: ``(user, project, root)``: start filling an empty catalogue.
    refresh: Callable | None = None
    #: ``user_workspace.ensure_workspace``'s signature: the Workspace's job.
    workspace: Callable | None = None


@dataclasses.dataclass(frozen=True)
class _GateOp:
    """What :mod:`.grade_gate` reads of an operation."""

    package: str
    verb: str


def runner_for(spec: ToolSpec, parts: Container):
    """The ``run`` of the pane action of container tool *spec*."""

    def run(ctx: ActionContext, arguments: dict) -> ActionResult:
        from . import grade_gate
        from .container_operations import timeout_seconds

        root = (parts.project_root or _default_project_root)(ctx.project)
        if root is None or not Path(root).is_dir():
            return ActionResult(
                {"ok": False, "error": "The project has no folder here."}
            )
        op = _GateOp(package=spec.group, verb=spec.name.rsplit("_", 1)[-1])
        refused = grade_gate.regrade_refusal(ctx, op, arguments) or grade_gate.refusal(
            ctx, op, arguments
        )
        if refused is not None:
            return ActionResult(grade_gate.refused_result(refused))
        from apps.workspace.console_app.services.user_workspace import (
            WorkspaceUnavailable,
        )

        progress = _Progress()
        shown = [""]
        try:
            result = run_where_tools_run(
                ctx,
                parts,
                Path(root),
                lambda dirs, timeout: call_command(spec.name, arguments, dirs, timeout),
                timeout=timeout_seconds(),
                on_progress=progress,
                shown=shown,
            )
        except WorkspaceUnavailable as exc:
            return ActionResult(
                {"ok": False, **exc.as_result(), "image": shown[0],
                 **progress.steps("failed")}
            )  # fmt: skip
        where = {"image": shown[0], "ran_on": result["ran_on"], **progress.steps("ok")}
        payload, error = parse_output(result)
        if not error and not isinstance(payload, dict):
            error = "The SciTeX tool's result was not an object."
        if error:
            return ActionResult({"ok": False, "error": error, **where})
        if payload.get("is_error"):
            return ActionResult(
                {"ok": False, "error": first_text(payload.get("content")), **where}
            )
        return ActionResult(
            {"ok": True, "result": content_of(payload.get("content")), **where}
        )

    return run


def run_where_tools_run(
    ctx: ActionContext,
    parts: Container,
    root: Path,
    command: Callable[[list[str], int], list[str]],
    *,
    timeout: int,
    on_progress: Callable | None = None,
    shown: list | None = None,
) -> dict:
    """Run ``command(dirs, timeout)`` where the project's tools run; the runner's result.

    The one run path of every container command (a tool, its lint): the
    project's image through ``user_workspace.run_for_project``. *shown*, a
    one-item list, gets the image's label as soon as it is known. Raises
    ``WorkspaceUnavailable``.
    """
    from apps.workspace.console_app.services.user_workspace import run_for_project

    from .container_operations import default_runner

    dirs = (parts.project_dirs or container_project_dirs)(ctx, root)
    image = project_image_of(ctx, root)
    if shown is not None:
        shown[0] = image_label(image)
    return run_for_project(
        ctx.user,
        ctx.project,
        root,
        command(dirs, timeout),
        image=image,
        timeout=timeout,
        on_progress=on_progress,
        runner=parts.runner or default_runner(),
        workspace=parts.workspace,
    )


class _Progress:
    """The Workspace start of one run, as a sub-step line of the pane's step.

    ``user_workspace.ensure_workspace`` calls it with the line ("Starting
    SciTeX Workspace…") when it starts the Workspace; the step's result then
    carries it as a ``steps`` entry, which the pane shows under the step's
    tag (``step_events.substeps``).
    """

    def __init__(self):
        self.label, self.since = "", 0.0

    def __call__(self, label: str) -> None:
        self.label, self.since = label, time.monotonic()

    def steps(self, status: str) -> dict:
        if not self.label:
            return {}
        seconds = round(time.monotonic() - self.since, 1)
        return {"steps": [{"label": self.label, "seconds": seconds, "status": status}]}


# EOF
