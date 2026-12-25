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
  at creation (a version no longer kept fails), else the current one. The
  result carries ``"image": "<id> (<source>)"`` and ``"ran_on"``.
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
  checks of :mod:`.grade_gate`, through ``user_workspace.run_for_project``:
  ONLY in the SciTeX Workspace of the project's owner (the user's own, a
  collaborator's owner's, an organisation's), after the Hub's permission
  check, on the project's image, started first when it is stopped (a
  sub-step line "Starting SciTeX Workspace…" / "Starting <org>'s SciTeX
  Workspace…") and billed to the owner; every reason it cannot is the
  tool's failure (``WorkspaceUnavailable``), never another run path;
  ``ran_on`` says where and for whom. Bounded by
  ``SCITEX_HUB_ASSISTANT_CONTAINER_TIMEOUT_SECONDS``. A tool whose verb only
  reads (:func:`only_reads`) needs view rights, any other edit
  rights. A name with a verb of ``SCITEX_HUB_ASSISTANT_CONTAINER_CONFIRM_VERBS``
  (empty: :data:`DEFAULT_CONFIRM_VERBS`) waits for the user's Confirm.

Nothing is offered when ``SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED`` is
off (default on).
"""

from __future__ import annotations

import fnmatch
import logging
import re
from pathlib import Path

from django.conf import settings

from .actions import ActionContext, AssistantAction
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
from .container_run import (  # noqa: F401 - re-exported
    Container,
    _default_project_root,
    container_project_dirs,
    project_image_of,
    runner_for,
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

_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def enabled() -> bool:
    """The kill switch: ``SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED``."""
    return bool(getattr(settings, "SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED", True))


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
    from .lint_feedback import linter_for

    confirm = set(spec.name.split("_")[1:]) & verbs
    description = spec.description.strip()
    if len(description) > DESCRIPTION_CHARS:
        description = description[: DESCRIPTION_CHARS - 3].rstrip() + "..."
    return AssistantAction(
        name=spec.name,
        app="SciTeX",
        title=spec.name,
        description=description,
        run=runner_for(spec, parts),
        parameters=_parameters(spec.schema),
        needs_project=True,
        needs_edit=not only_reads(spec.name, verbs),
        destructive=bool(confirm & DESTRUCTIVE_VERBS),
        exposing=bool(confirm - DESTRUCTIVE_VERBS),
        summary=spec.description,
        package=spec.group,
        # A deleting word first: it is the effect the confirm card must name.
        verb=min(confirm & DESTRUCTIVE_VERBS or confirm, default=""),
        timeout_seconds=timeout_seconds(),
        # The code it writes is linted where it ran (lint_feedback).
        workspace_lint=linter_for(parts),
        container=True,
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

    Without a project (or its folder), those of the shared image. None at
    all (and no refresh) for a project whose tools cannot run (its recorded
    version is no longer kept): :func:`figure_tools_note` says why.
    """
    from apps.workspace.console_app.services.user_workspace import (
        WorkspaceUnavailable,
    )
    from apps.workspace.console_app.services.workspace_owner import owner_name

    from . import container_catalogue

    version = image_version()
    if ctx.project is not None:
        try:
            root = (parts.project_root or _default_project_root)(ctx.project)
            if root is not None:
                version = container_catalogue.project_version(
                    owner_name(ctx.project), Path(root)
                )
        except WorkspaceUnavailable:
            return []
        except Exception:  # noqa: BLE001 - a turn never fails for the catalogue
            logger.exception("the project's image could not be resolved")
    return container_catalogue.catalogue(version)


def first_names(names: list[str]) -> str:
    """The first of *names*, and how many more there are."""
    more = len(names) - MAX_FIGURE_NAMES
    shown = ", ".join(names[:MAX_FIGURE_NAMES])
    return f"{shown} and {more} more" if more > 0 else shown


def figure_tools_note(
    ctx: ActionContext,
    actions: list[AssistantAction],
    *,
    searched: bool = False,
    catalogue: list[ToolSpec] | None = None,
    container: Container | None = None,
) -> str:
    """What the model is told about making figures this turn ("" = nothing to add).

    The figure tools it has, by name; else the fact that leaves it without
    them, so it reports that fact instead of inventing a limit of "this
    environment". A tool left out by a gate of :func:`.actions.toolset_for`
    (no project, view rights only, a model without tools) is already reported
    by :mod:`.availability`, so nothing is added for it. *catalogue* replaces
    the cached ``list``, as in :func:`container_actions`. *searched*: the AI finds
    its tools itself (``tool_search``), so none is named.
    """
    if not enabled() or not FIGURE_GROUPS & allowed_groups():
        return (
            "The figure tools (FigRecipe) are switched off on this server. If "
            "the user asks for a figure, tell them exactly that."
        )
    names = [a.name for a in actions if not a.operation and a.package in FIGURE_GROUPS]
    if names and searched:
        return (
            "You make figures yourself with FigRecipe, in the selected project. "
            "There is a tool for each kind of figure: look for it with find_tools "
            "('box plot', 'line with error band'), run it with use_tool, and say "
            "where the figure was saved."
        )
    if names:
        shown = first_names(names)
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
    blocked = _why_unrunnable(ctx, container or Container())
    if blocked:
        return (
            f"The SciTeX tools of this project cannot run: {blocked} If the "
            "user asks for a figure, tell them exactly that."
        )
    tools = (
        catalogue if catalogue is not None else _cached(ctx, container or Container())
    )
    failed = _refresh_failure(ctx, container or Container()) if tools is None else ""
    if failed:
        return (
            "The figure tools (FigRecipe) of this project's image could not be "
            f"listed: {failed} If the user asks for a figure, tell them exactly "
            "that."
        )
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


def _why_unrunnable(ctx: ActionContext, parts: Container) -> str:
    """Why the selected project's tools cannot run at all, or ""."""
    from apps.workspace.console_app.services.user_workspace import (
        WorkspaceUnavailable,
    )

    if ctx.project is None:
        return ""
    try:
        root = (parts.project_root or _default_project_root)(ctx.project)
        if root is not None:
            project_image_of(ctx, Path(root))
    except WorkspaceUnavailable as exc:
        return exc.message
    except Exception:  # noqa: BLE001 - a turn never fails for the note
        logger.exception("the project's image could not be resolved")
    return ""


def _refresh_failure(ctx: ActionContext, parts: Container) -> str:
    """Why the last listing of the project's image could not run, or ""."""
    from apps.workspace.console_app.services.workspace_owner import owner_name

    from . import container_catalogue

    if ctx.project is None:
        return ""
    try:
        root = (parts.project_root or _default_project_root)(ctx.project)
        if root is None:
            return ""
        version = container_catalogue.project_version(
            owner_name(ctx.project), Path(root)
        )
        return container_catalogue.refresh_failure(ctx.user.username, version)
    except Exception:  # noqa: BLE001 - a turn never fails for the note
        logger.exception("the last refresh's outcome could not be read")
        return ""


def _start_refresh(ctx: ActionContext, parts: Container) -> None:
    if ctx.project is None:
        return  # the container runs for a project
    try:
        root = (parts.project_root or _default_project_root)(ctx.project)
        if root is not None:
            (parts.refresh or request_refresh)(ctx.user, ctx.project, Path(root))
    except Exception:  # noqa: BLE001 - a turn never fails for the catalogue
        logger.exception("container tools refresh not started")


# EOF
