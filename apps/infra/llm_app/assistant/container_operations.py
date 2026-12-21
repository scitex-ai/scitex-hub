"""SciTeX tools run in the user's Apptainer container, offered to the pane.

Operator, 2026-12-21 (uid 3339, "1a"): the web AI pane uses every SciTeX
package's tools by running them inside the user's container, and settings
choose which. 2026-12-22 (uids 3352-3354): "make a figure" means the AI makes
it with FigRecipe, in the project, and says it is done; every computation
keeps its history in the project (Live Paper). The Hub's own
``figrecipe.figures.render`` only returns an image and stores nothing.

* **The client** (:mod:`.container_client`): an MCP client of the SciTeX
  umbrella server built in its own interpreter (else ``scitex mcp start``
  over stdio), run as ``python -I -c CLIENT_SOURCE call <tool> <json>`` in
  the project's folder as the container sees it
  (:func:`container_project_dirs`).
* **The catalogue** (:mod:`.container_catalogue`): ``list``'s answer, cached
  per image version (the selected project's). Empty: no container tools,
  and a refresh starts.
* **Which image.** The project's (``agent_environment.project_image``,
  operator 2026-12-22): the user's own container, else the version recorded
  at creation, else the current one. The run attaches to the allocation
  only when its instance runs that image (:func:`attaches`); the result
  carries ``"image": "<id> (<source>)"``.
* **What is offered.** A tool's group is its name's prefix before the first
  ``_``. Offered are the groups of ``SCITEX_HUB_ASSISTANT_CONTAINER_GROUPS``
  (empty: :data:`DEFAULT_GROUPS`) minus ``NEVER_OFFERED``, minus the groups
  the user switched off on the MCP Tools page (:func:`switched_off_groups`),
  and of those the figure tools (:data:`FIGURE_PATTERNS`) on every page, plus
  the tools whose NAMES match the page's app patterns
  (``SCITEX_HUB_ASSISTANT_APP_TOOLS``, the map :mod:`.shared_operations`
  reads; ``"*"`` matches all). Operator, 2026-12-22 (uids 3406, 3408):
  figures are cross-app, so no page of the Hub may lack them.
* **What the model is told** (:func:`figure_tools_note`): the figure tools
  it has, by name, or the fact that leaves it without them (switched off on
  this server, switched off by the user, not listed yet), never a guess.
* **How one runs.** For the selected project, after the material-grade
  checks of :mod:`.grade_gate`, through ``run_in_user_allocation`` (the
  user's SLURM allocation, else a local ``apptainer exec``; always the local
  one for a project not in the user's home, :func:`in_user_home`), bounded by
  ``SCITEX_HUB_ASSISTANT_CONTAINER_TIMEOUT_SECONDS``. A tool whose verb only
  reads (:func:`only_reads`) needs view rights, any other edit
  rights. A name with a verb of ``SCITEX_HUB_ASSISTANT_CONTAINER_CONFIRM_VERBS``
  (empty: :data:`DEFAULT_CONFIRM_VERBS`) waits for the user's Confirm.

Nothing is offered when ``SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED`` is
off (default on).
"""

from __future__ import annotations

import dataclasses
import fnmatch
import logging
import re
from pathlib import Path
from typing import Callable

from django.conf import settings

from .actions import ActionContext, ActionResult, AssistantAction
from .container_catalogue import (  # noqa: F401 - re-exported
    NEVER_OFFERED,
    ToolSpec,
    catalogue,
    image_label,
    image_version,
    refresh_catalogue,
    request_refresh,
    store_catalogue,
    tool_group,
)
from .container_client import (  # noqa: F401 - re-exported
    CLIENT_SOURCE,
    MARK,
    call_command,
    content_of,
    first_text,
    list_command,
    parse_output,
)

logger = logging.getLogger(__name__)

# fmt: off
#: Offered when ``SCITEX_HUB_ASSISTANT_CONTAINER_GROUPS`` is empty.
DEFAULT_GROUPS = (
    "plt", "figrecipe", "writer", "clew", "dataset", "scholar", "io", "stats",
    "session", "template", "introspect", "notebook",
)
#: Tool-name verbs that wait for the user's Confirm when the setting is empty.
DEFAULT_CONFIRM_VERBS = (
    "delete", "remove", "clean", "purge", "reset", "run", "exec", "execute",
    "submit", "kill", "cancel", "push", "publish", "send", "upload",
)
#: Tool-name words of a tool that only reads. MCP tool names carry the verb
#: anywhere (``scholar_scholar_search_papers``), so every word counts, unlike
#: ``file_changes.only_reads`` (last word only).
READ_WORDS = frozenset({
    "list", "get", "read", "search", "find", "describe", "inspect", "info",
    "status", "show", "check", "validate", "verify", "recommend", "format",
})
#: Words that make a tool a writer even beside a read word (``download`` puts
#: a file in the project).
WRITE_WORDS = frozenset({
    "save", "write", "create", "add", "update", "set", "download", "export",
    "generate", "render", "compose", "crop", "init", "new", "make", "edit",
    "move", "copy", "rename", "import", "fetch", "plot", "register", "link",
})
# fmt: on
#: Of the confirmed verbs, those that delete or overwrite the user's data.
DESTRUCTIVE_VERBS = frozenset({"delete", "remove", "clean", "purge", "reset"})
#: A switch of the MCP Tools page (``Profile.mcp_preferences``) that covers
#: more tool groups than the one of its own name: PLT covers FigRecipe, whose
#: tools are the plotting tools (the page has no FIGRECIPE switch).
GROUP_ALIASES = {"plt": ("plt", "figrecipe")}
#: The figure tools, offered on every page the pane opens on, whatever the
#: page's app patterns (figures are cross-app).
FIGURE_PATTERNS = ("figrecipe_*", "plt_*")
FIGURE_GROUPS = frozenset({"figrecipe", "plt"})
#: Figure tools named in the model's note (the rest are counted).
MAX_FIGURE_NAMES = 12
DEFAULT_TIMEOUT_SECONDS = 180
#: Where ``apptainer_runner.build_apptainer_exec_cmd`` binds the project.
FALLBACK_PROJECT_DIR = "/workspace"

_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def enabled() -> bool:
    """The kill switch: ``SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED``."""
    return bool(
        getattr(settings, "SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED", True)
    )


def allowed_groups() -> frozenset[str]:
    """The configured groups (empty: :data:`DEFAULT_GROUPS`), never ``NEVER_OFFERED``."""
    configured = getattr(settings, "SCITEX_HUB_ASSISTANT_CONTAINER_GROUPS", ())
    groups = {str(g).strip().lower() for g in (configured or DEFAULT_GROUPS)}
    return frozenset(g for g in groups if g) - NEVER_OFFERED


def timeout_seconds() -> int:
    """The longest one container call may take (seconds)."""
    try:
        value = int(
            getattr(settings, "SCITEX_HUB_ASSISTANT_CONTAINER_TIMEOUT_SECONDS", 0)
        )
    except (TypeError, ValueError):
        value = 0
    return value if value > 0 else DEFAULT_TIMEOUT_SECONDS


def confirm_verbs() -> frozenset[str]:
    configured = getattr(settings, "SCITEX_HUB_ASSISTANT_CONTAINER_CONFIRM_VERBS", ())
    return frozenset(str(v).lower() for v in (configured or DEFAULT_CONFIRM_VERBS))


def switched_off_groups(user) -> frozenset[str]:
    """Tool groups the user switched off on the MCP Tools page.

    A switch is its group's name in upper case: ``STATS`` off turns off
    ``stats_*``, exactly as ``SCITEX_MCP_USE_STATS=0`` unmounts the ``stats``
    namespace of ``scitex mcp start``. :data:`GROUP_ALIASES` adds the groups
    one switch covers beyond its own name (PLT: ``plt_*`` and ``figrecipe_*``).
    """
    from .shared_operations import user_switched_off

    off = set()
    for group in user_switched_off(user):
        key = group.replace("-", "_")
        off.update(GROUP_ALIASES.get(key, (key,)))
    return frozenset(off)


def default_runner():
    from apps.workspace.console_app.services.apptainer_runner import (
        run_in_user_allocation,
    )

    return run_in_user_allocation


def _default_project_root(project) -> Path | None:
    from apps.infra.project_app.services.file_changes import project_root

    return project_root(project)


def in_user_home(ctx: ActionContext, root: Path | None = None) -> bool:
    """Whether the selected project is in the user's home as their allocation sees it.

    Only then does the run attach to the allocation, whose instance mounts
    only the user's home; any other project (a collaborator's, an
    organisation's, a remote one) runs in the local ``apptainer exec``, which
    binds the project at ``/workspace``
    (``file_changes.in_user_home``).
    """
    from apps.infra.project_app.services.file_changes import in_user_home as _in

    return _in(ctx.project, ctx.user, root)


def container_project_dirs(ctx: ActionContext, root: Path) -> list[str]:
    """Where the container may see the project, in the order tried.

    The user's allocation mounts their home with each own project at
    ``/home/<user>/proj/<slug>`` (``scitex_container.apptainer.build_exec_args``);
    the local fallback binds the project at ``/workspace``
    (``apptainer_runner.build_apptainer_exec_cmd``). The home path is tried
    only for a project in the user's home (:func:`in_user_home`): for a
    collaborator it would name the user's own project of the same slug, and
    an organisation's project is not in anyone's home.
    """
    dirs = []
    if in_user_home(ctx, root):
        dirs.append(f"/home/{ctx.user.username}/proj/{ctx.project.slug}")
    dirs.append(FALLBACK_PROJECT_DIR)
    return dirs


def project_image_of(ctx: ActionContext, root: Path) -> dict:
    """The image the project's tools run on (``agent_environment.project_image``)."""
    from apps.infra.project_app.services.agent_environment import project_image

    return project_image(root, username=ctx.user.username)


def attaches(ctx: ActionContext, root: Path, image: dict) -> bool:
    """Whether a run attaches to the user's allocation.

    Only for a project in the user's home (:func:`in_user_home`), and only
    when the allocation's instance runs the project's image
    (``apptainer_runner.allocation_runs``); else the local ``apptainer
    exec`` of that image.
    """
    from apps.workspace.console_app.services.apptainer_runner import allocation_runs

    return in_user_home(ctx, root) and allocation_runs(image["path"], ctx.user.username)


@dataclasses.dataclass(frozen=True)
class Container:
    """How a container tool runs; each part replaceable (tests, local checks)."""

    #: ``run_in_user_allocation``'s signature; called with ``attach``.
    runner: Callable | None = None
    #: ``project -> Path``: the project's directory on this host.
    project_root: Callable | None = None
    #: ``(ctx, root) -> [dir, ...]``: the project as the container sees it.
    project_dirs: Callable | None = None
    #: ``(username, root)``: start filling an empty catalogue.
    refresh: Callable | None = None


@dataclasses.dataclass(frozen=True)
class _GateOp:
    """What :mod:`.grade_gate` reads of an operation."""

    package: str
    verb: str


def _runner_for(spec: ToolSpec, parts: Container):
    def run(ctx: ActionContext, arguments: dict) -> ActionResult:
        from . import grade_gate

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
        dirs = (parts.project_dirs or container_project_dirs)(ctx, Path(root))
        timeout = timeout_seconds()
        image = project_image_of(ctx, Path(root))
        result = (parts.runner or default_runner())(
            ctx.user.username,
            call_command(spec.name, arguments, dirs, timeout),
            Path(root),
            timeout=timeout,
            attach=attaches(ctx, Path(root), image),
            container_path=image["path"],
        )
        shown = image_label(image)
        payload, error = parse_output(result)
        if not error and not isinstance(payload, dict):
            error = "The SciTeX tool's result was not an object."
        if error:
            return ActionResult({"ok": False, "error": error, "image": shown})
        if payload.get("is_error"):
            return ActionResult(
                {"ok": False, "error": first_text(payload.get("content")),
                 "image": shown}
            )  # fmt: skip
        return ActionResult(
            {"ok": True, "result": content_of(payload.get("content")), "image": shown}
        )

    return run


def _parameters(schema: dict) -> dict:
    params = dict(schema) if isinstance(schema, dict) else {}
    params["type"] = "object"
    params.setdefault("properties", {})
    return params


def only_reads(name: str, verbs: frozenset[str] = frozenset()) -> bool:
    """Whether tool *name* only reads: a read word, and no write or confirmed verb."""
    words = set(name.split("_")[1:])
    return bool(words & READ_WORDS) and not words & (WRITE_WORDS | verbs)


def _action(spec: ToolSpec, parts: Container, verbs: frozenset[str]) -> AssistantAction:
    from .container_catalogue import DESCRIPTION_CHARS

    confirm = set(spec.name.split("_")[1:]) & verbs
    description = spec.description.strip()
    if len(description) > DESCRIPTION_CHARS:
        description = description[: DESCRIPTION_CHARS - 3].rstrip() + "..."
    return AssistantAction(
        name=spec.name,
        app="SciTeX",
        title=spec.name,
        description=description,
        run=_runner_for(spec, parts),
        parameters=_parameters(spec.schema),
        needs_project=True,
        needs_edit=not only_reads(spec.name, verbs),
        destructive=bool(confirm & DESTRUCTIVE_VERBS),
        exposing=bool(confirm - DESTRUCTIVE_VERBS),
        summary=spec.description,
        package=spec.group,
        timeout_seconds=timeout_seconds(),
    )


def container_actions(
    ctx: ActionContext,
    *,
    catalogue: list[ToolSpec] | None = None,
    container: Container | None = None,
) -> list[AssistantAction]:
    """The container tools this page may offer, as pane actions.

    *catalogue* replaces the cached ``list`` of the current image, *container*
    how a tool runs (:class:`Container`). An empty cache offers none and
    starts filling it for the selected project.
    """
    if not enabled():
        return []
    from .app_operations import page_package
    from .shared_operations import app_tool_patterns

    patterns = FIGURE_PATTERNS + app_tool_patterns(page_package(ctx.page))
    parts = container or Container()
    tools = catalogue if catalogue is not None else _cached(ctx, parts)
    if tools is None:
        _start_refresh(ctx, parts)
        return []
    groups = allowed_groups() - switched_off_groups(ctx.user)
    verbs = confirm_verbs()
    return [
        _action(spec, parts, verbs)
        for spec in tools
        if _NAME.match(spec.name)
        and spec.group in groups
        and any(fnmatch.fnmatchcase(spec.name, p) for p in patterns)
    ]


def _cached(ctx: ActionContext, parts: Container) -> list[ToolSpec] | None:
    """The listed tools of the image the selected project runs on.

    Without a project (or its folder), those of the shared image.
    """
    from . import container_catalogue

    version = image_version()
    if ctx.project is not None:
        try:
            root = (parts.project_root or _default_project_root)(ctx.project)
            if root is not None:
                version = container_catalogue.project_version(
                    ctx.user.username, Path(root)
                )
        except Exception:  # noqa: BLE001 - a turn never fails for the catalogue
            logger.exception("the project's image could not be resolved")
    return container_catalogue.catalogue(version)


def figure_tools_note(
    ctx: ActionContext,
    actions: list[AssistantAction],
    *,
    catalogue: list[ToolSpec] | None = None,
    container: Container | None = None,
) -> str:
    """What the model is told about making figures this turn ("" = nothing to add).

    The figure tools it has, by name; else the fact that leaves it without
    them, so it reports that fact instead of inventing a limit of "this
    environment". A tool left out by a gate of :func:`.actions.toolset_for`
    (no project, view rights only, a model without tools) is already reported
    by :mod:`.availability`, so nothing is added for it. *catalogue* replaces
    the cached ``list``, as in :func:`container_actions`.
    """
    if not enabled() or not FIGURE_GROUPS & allowed_groups():
        return (
            "The figure tools (FigRecipe) are switched off on this server. If "
            "the user asks for a figure, tell them exactly that."
        )
    names = [
        a.name for a in actions if not a.operation and a.package in FIGURE_GROUPS
    ]
    if names:
        shown = ", ".join(names[:MAX_FIGURE_NAMES])
        more = len(names) - MAX_FIGURE_NAMES
        if more > 0:
            shown += f" and {more} more"
        return (
            "You make figures yourself with FigRecipe, in the selected "
            f"project: your figure tools are {shown}. When the user asks for a "
            "figure, call them and say where the figure was saved."
        )
    if FIGURE_GROUPS <= switched_off_groups(ctx.user):
        return (
            "The user switched the figure tools (FigRecipe) off in their MCP "
            "Tools settings (PLT). If they ask for a figure, tell them that."
        )
    tools = catalogue if catalogue is not None else _cached(ctx, container or Container())
    if tools is None:
        return (
            "The figure tools (FigRecipe) of this project's image are still "
            "being listed; they are offered from a later message. If the user "
            "asks for a figure now, tell them exactly that."
        )
    if not any(spec.group in FIGURE_GROUPS for spec in tools):
        return (
            "This project's image has no figure tools (FigRecipe). If the user "
            "asks for a figure, tell them exactly that."
        )
    return ""


def _start_refresh(ctx: ActionContext, parts: Container) -> None:
    if ctx.project is None:
        return  # the container runs for a project
    try:
        root = (parts.project_root or _default_project_root)(ctx.project)
        if root is not None:
            (parts.refresh or request_refresh)(ctx.user.username, Path(root))
    except Exception:  # noqa: BLE001 - a turn never fails for the catalogue
        logger.exception("container tools refresh not started")


# EOF
