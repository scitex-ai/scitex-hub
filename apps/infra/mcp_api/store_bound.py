# -*- coding: utf-8 -*-
# File: apps/infra/mcp_api/store_bound.py
"""Claim/provenance-store MCP tools run against the CALLER'S project store.

WHY. The Hub serves the scitex umbrella MCP server in its own process, at
``/mcp`` (``config/asgi.py``) and as REST at ``/api/v1/tools/``
(``discovery.py``). A writer claim/compile/export tool or a clew tool called
there would otherwise open the store the PROCESS ENVIRONMENT names
(``SCITEX_STORE_DSN``). That store belongs to the deployment, never to a
tenant: on dev, ``config/settings/_optional_apps.py`` publishes the shared
fleet cards store there, a cross-tenant leak (card
``hub-writer-surfaces-env-store-fallback-20261204``). hub#1369 refused these
tools outright. This module restores them with the store of the project the
caller names (card ``hub-mcp-claim-tools-project-store-20261204``):

* **who**: the REST view's authenticated user (``caller_scope``), or the
  bearer API key's user on ``/mcp``;
* **which project**: the ``X-SciTeX-Project: owner/slug`` header, looked up
  with ``find_accessible_project``. A project the caller cannot open and a
  project that does not exist get the SAME refusal, so a refusal never says
  whether a project exists;
* **which store**: ``scitex_sdk.host.store_access(<request bound to that
  user>, "owner/slug")``. It is passed explicitly: writer's
  ``claims_store_scope`` (claim ops, compiles and their engine subprocesses)
  and clew's ``project_store``. The process environment is never used;
* **no store**: writer tools return writer's own no-store refusal, and clew
  tools are refused with the same message;
* path arguments are confined to the project's directory.

``clew_rerun_*`` stay refused: they re-execute recorded scripts, which the
Hub never runs inside its own process.

One FastMCP middleware on the shared umbrella server covers both surfaces,
because the REST bridge calls through the same server (``discovery._bind_tool``).
"""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Iterator, Optional

from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import Middleware

__all__ = [
    "NO_STORE_MESSAGE",
    "OUTSIDE_PROJECT_MESSAGE",
    "PROJECT_HEADER",
    "PROJECT_NOT_FOUND_MESSAGE",
    "PROJECT_REQUIRED_MESSAGE",
    "RERUN_REFUSED_MESSAGE",
    "SELF_HTTP_REFUSED_MESSAGE",
    "ProjectStoreForTools",
    "caller_scope",
    "install",
    "is_always_refused",
    "is_store_bound",
]

#: Tool-name prefixes that open a project's claim or provenance store. Names
#: are matched with and without the umbrella's mount prefix (``writer_writer_``,
#: ``clew_clew_``) and the Hub's own mount aliases (``cloud_``/``hub_``).
_PREFIXES = (
    "writer_claim_",
    "writer_compile_",
    "writer_export_",
    "clew_",
    "api_writer_",
)

#: Writer tools under those prefixes that never open a store.
_ALLOWED = frozenset({"writer_compile_content"})

#: Store-bound tools the Hub never runs in its own process.
_ALWAYS_REFUSED = ("clew_rerun_",)

#: The Hub's HTTP-client tools (scitex_hub._mcp_tools.api) for writer. Mounted
#: in the Hub's own process (``hub_api_*`` / ``cloud_api_*``) they would call
#: the Hub's HTTP API with the SERVER's credentials, not the caller's: refused.
#: External agents call them from their own machine, with their own key.
_SELF_HTTP = ("api_writer_",)

#: Mount prefixes in front of a leaf tool name.
_MOUNTS = ("cloud_", "hub_", "writer_", "clew_")

#: Arguments that name a file or directory; confined to the project root.
_PATH_ARGUMENTS = (
    "project_dir",
    "root_path",
    "path",
    "file_path",
    "source_file",
    "output_file",
    "tex_file",
)

#: How a caller names the project (same header on /mcp and /api/v1/tools).
PROJECT_HEADER = "X-SciTeX-Project"

PROJECT_REQUIRED_MESSAGE = (
    "'{name}' works on one project's claim store. Name the project with the "
    f"{PROJECT_HEADER}: owner/slug header."
)
#: The same text for a project that does not exist and one the caller cannot
#: open, so a refusal never reveals which.
PROJECT_NOT_FOUND_MESSAGE = "Project not found."
OUTSIDE_PROJECT_MESSAGE = "'{argument}' must be inside the project."
NO_STORE_MESSAGE = (
    "No claim store is configured for this project on this server, so "
    "'{name}' cannot run. Please ask the server administrator to enable the "
    "claim store for this project."
)
SELF_HTTP_REFUSED_MESSAGE = (
    "'{name}' would call the Hub's HTTP API with the server's credentials, so "
    "it is refused inside the Hub. Call POST /apps/writer/api/compile?project="
    "owner/slug with your own API key (the editor compile runs against that "
    "project's claim store)."
)
RERUN_REFUSED_MESSAGE = (
    "'{name}' re-executes recorded scripts, which the Hub does not run inside "
    "its own process. Re-run them in the project's terminal or compute."
)

#: (user, project reference) set by the REST view for the call it makes.
_CALLER: ContextVar[Optional[tuple]] = ContextVar("scitex_hub_mcp_caller", default=None)


def _candidates(name: str) -> set[str]:
    """``name`` and every suffix left after peeling known mount prefixes."""
    seen = {name}
    pending = [name]
    while pending:
        current = pending.pop()
        for mount in _MOUNTS:
            if current.startswith(mount):
                rest = current[len(mount) :]
                if rest and rest not in seen:
                    seen.add(rest)
                    pending.append(rest)
    return seen


def is_store_bound(name: str) -> bool:
    """True when ``name`` is a writer claim/compile/export tool or a clew tool."""
    candidates = _candidates(name)
    if candidates & _ALLOWED:
        return False
    return any(c.startswith(_PREFIXES) for c in candidates)


def is_always_refused(name: str) -> bool:
    """True for store-bound tools the Hub never runs in its own process."""
    refused = _ALWAYS_REFUSED + _SELF_HTTP
    return any(c.startswith(refused) for c in _candidates(name))


def _refusal_message(name: str) -> str:
    if any(c.startswith(_SELF_HTTP) for c in _candidates(name)):
        return SELF_HTTP_REFUSED_MESSAGE.format(name=name)
    return RERUN_REFUSED_MESSAGE.format(name=name)


def _is_writer_tool(name: str) -> bool:
    return any(c.startswith("writer_") for c in _candidates(name))


@contextmanager
def caller_scope(user, project_ref: Optional[str]) -> Iterator[None]:
    """Name the caller for the MCP calls made in this block (REST bridge)."""
    token = _CALLER.set((user, project_ref))
    try:
        yield
    finally:
        _CALLER.reset(token)


def _user_for_key(raw_key: str, client_ip: str):
    from apps.infra.accounts_app.auth import resolve_api_key

    key, _reason = resolve_api_key(raw_key, client_ip)
    return key.user if key is not None else None


async def _resolve_caller() -> tuple:
    """(user, project reference) of this call, or (None, None)."""
    caller = _CALLER.get()
    if caller is not None:
        return caller
    try:
        from fastmcp.server.dependencies import get_http_request

        request = get_http_request()
    except Exception:  # noqa: BLE001 - no HTTP request: no caller
        return None, None
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer ") or not auth[7:].strip():
        return None, None
    from asgiref.sync import sync_to_async

    client = getattr(request, "client", None)
    user = await sync_to_async(_user_for_key)(
        auth[7:].strip(), getattr(client, "host", "") or ""
    )
    return user, request.headers.get(PROJECT_HEADER.lower())


def _project_and_store(user, project_ref: str):
    """(project, project root, StoreAccess or None); (None, None, None) if hidden.

    Runs on a sync_to_async worker thread; its database connection is closed
    afterwards so no idle connection outlives the call.
    """
    from django.db import connection

    try:
        return _lookup(user, project_ref)
    finally:
        connection.close()


def _lookup(user, project_ref: str):
    from django.http import HttpRequest
    from scitex_sdk.host import CapabilityUnavailable, store_access

    from apps.infra.project_app.services.filesystem.paths import (
        get_project_root_path,
    )
    from apps.infra.project_app.services.project_scope import (
        find_accessible_project,
    )

    project = find_accessible_project(user, project_ref)
    if project is None:
        return None, None, None
    root = get_project_root_path(project.owner, project)
    request = HttpRequest()
    request.user = user
    reference = f"{project.owner.username}/{project.slug}"
    try:
        access = store_access(request, reference)
    except CapabilityUnavailable:
        access = None
    return project, root, access


def _confine(arguments: dict, root: Path) -> dict:
    """Path arguments resolved inside ``root``; refuse anything outside it."""
    confined = dict(arguments)
    base = root.resolve()
    for argument in _PATH_ARGUMENTS:
        value = confined.get(argument)
        if not isinstance(value, str) or not value:
            continue
        candidate = Path(value)
        resolved = (
            candidate if candidate.is_absolute() else base / candidate
        ).resolve()
        if resolved != base and base not in resolved.parents:
            raise ToolError(OUTSIDE_PROJECT_MESSAGE.format(argument=argument))
        confined[argument] = str(resolved)
    return confined


class ProjectStoreForTools(Middleware):
    """Run store-bound tools against the caller's project store, or refuse."""

    async def on_list_tools(self, context, call_next):
        tools = await call_next(context)
        return [tool for tool in tools if not is_always_refused(tool.name)]

    async def on_call_tool(self, context, call_next):
        name = context.message.name
        if not is_store_bound(name):
            if _candidates(name) & _ALLOWED:
                user, _ = await _resolve_caller()
                with _in_the_name_of(user):
                    return await call_next(context)
            return await call_next(context)
        if is_always_refused(name):
            raise ToolError(_refusal_message(name))
        user, project_ref = await _resolve_caller()
        if user is None or not getattr(user, "is_authenticated", False):
            raise ToolError(PROJECT_NOT_FOUND_MESSAGE)
        if not project_ref:
            raise ToolError(PROJECT_REQUIRED_MESSAGE.format(name=name))

        from asgiref.sync import sync_to_async

        project, root, access = await sync_to_async(_project_and_store)(
            user, project_ref
        )
        if project is None or root is None:
            raise ToolError(PROJECT_NOT_FOUND_MESSAGE)

        writer_tool = _is_writer_tool(name)
        arguments = _confine(context.message.arguments or {}, root)
        if writer_tool:
            arguments.setdefault("project_dir", str(root.resolve()))
        if access is None and not writer_tool:
            raise ToolError(NO_STORE_MESSAGE.format(name=name))

        message = context.message.model_copy(update={"arguments": arguments})
        with ExitStack() as stack:
            _enter_store(stack, writer_tool, access, root)
            if writer_tool:
                stack.enter_context(_in_the_name_of(user))
            return await call_next(context.copy(message=message))


def _in_the_name_of(user):
    """Whose compile it is, where compiles wait for a container."""
    from apps.workspace.writer_app.services.writer.slot_compile import for_person

    return for_person(user)


def _enter_store(stack: ExitStack, writer_tool: bool, access: Any, root: Path) -> None:
    """The caller's store (or writer's no-store state) for this call only."""
    import scitex_clew

    stack.enter_context(scitex_clew.project_root(str(root)))
    if writer_tool:
        from scitex_writer.compile import ClaimsStore, claims_store_scope

        store = (
            ClaimsStore(dsn=access.dsn, project_scope=access.project_scope)
            if access is not None
            else ClaimsStore.none()
        )
        stack.enter_context(claims_store_scope(store))
        return
    stack.enter_context(
        scitex_clew.project_store(access.dsn, project_scope=access.project_scope)
    )


def install(server) -> None:
    """Add the middleware to ``server`` once (idempotent)."""
    if getattr(server, "_scitex_hub_store_bound_denied", False):
        return
    server.add_middleware(ProjectStoreForTools())
    server._scitex_hub_store_bound_denied = True


# EOF
