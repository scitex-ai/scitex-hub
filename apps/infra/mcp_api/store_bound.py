# -*- coding: utf-8 -*-
# File: apps/infra/mcp_api/store_bound.py
"""Keep claim/provenance-store tools off the Hub's generic MCP surfaces.

WHY. The Hub serves the scitex umbrella MCP server in its own process, at
``/mcp`` (``config/asgi.py``) and as REST at ``/api/v1/tools/``
(``discovery.py``). A writer claim/compile tool or a clew tool called there
has no project scope. It opens the store the PROCESS ENVIRONMENT names
(``SCITEX_STORE_DSN``), which belongs to the deployment and never to a tenant.
On dev, ``config/settings/_optional_apps.py`` publishes the shared fleet cards
store there, so one user's claims would be read from, and written into, a
shared store: a cross-tenant leak (card
``hub-writer-surfaces-env-store-fallback-20261204``).

Per-project claim work already has scoped homes: writer's editor (compile with
``claims_store=`` from ``scitex_sdk.host.store_access``) and the clew app
(a per-request worker with that project's DSN). So these tools are refused on
the generic surfaces, with a message that says where to go. They are hidden
from listings and refused when called. One FastMCP middleware on the shared
server object covers both surfaces, because the REST bridge calls through the
same server (``discovery._bind_tool``).
"""

from __future__ import annotations

from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import Middleware

__all__ = [
    "STORE_BOUND_MESSAGE",
    "DenyStoreBoundTools",
    "install",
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
)

#: Writer tools under those prefixes that never open a store.
_ALLOWED = frozenset({"writer_compile_content"})

#: Mount prefixes in front of a leaf tool name.
_MOUNTS = ("cloud_", "hub_", "writer_", "clew_")

STORE_BOUND_MESSAGE = (
    "'{name}' reads or writes a project's claim store. The Hub's MCP tools "
    "run without a project store, so it is refused here. Use the project's "
    "Writer editor or Clew app, which run against that project's own store."
)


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


class DenyStoreBoundTools(Middleware):
    """Hide store-bound tools from listings; refuse them when called."""

    async def on_list_tools(self, context, call_next):
        tools = await call_next(context)
        return [tool for tool in tools if not is_store_bound(tool.name)]

    async def on_call_tool(self, context, call_next):
        name = context.message.name
        if is_store_bound(name):
            raise ToolError(STORE_BOUND_MESSAGE.format(name=name))
        return await call_next(context)


def install(server) -> None:
    """Add the middleware to ``server`` once (idempotent)."""
    if getattr(server, "_scitex_hub_store_bound_denied", False):
        return
    server.add_middleware(DenyStoreBoundTools())
    server._scitex_hub_store_bound_denied = True


# EOF
