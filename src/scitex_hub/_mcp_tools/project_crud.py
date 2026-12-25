#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: src/scitex_hub/_mcp_tools/project_crud.py
"""Project CRUD MCP tools for AI agents, over the Hub's v1 API.

Each tool calls :mod:`scitex_hub.project` (``hub.projects.*`` at
``/api/v1/hub/projects``) and returns JSON: ``{"success": true, ...}`` or the
server's problem as ``{"success": false, "error", "status", "code", ...}``.
"""

from __future__ import annotations

from .api import _json, _make_request


def _run(fn, *args, **kwargs) -> dict:
    """Call ``fn``; a refusal becomes the JSON error shape, never a traceback."""
    from .._v1 import HubApiError

    try:
        return {"success": True, **fn(*args, **kwargs)}
    except HubApiError as exc:
        return exc.as_dict()
    except (ValueError, RuntimeError) as exc:
        return {"success": False, "error": str(exc)}


def register_project_crud_tools(mcp) -> None:
    """Register project CRUD tools with FastMCP server."""
    from .. import project as hub_project

    @mcp.tool()
    async def project_list(q: str = "", limit: int = 0) -> str:
        """Use when the user asks to list SciTeX Hub projects, see what projects they own, or enumerate workspaces; replaces `scitex-hub project list` CLI invocations and raw HTTP calls to GET /api/v1/hub/projects.

        Args:
            q: Optional name fragment to filter by.
            limit: Maximum number of projects (0 = all).
        """
        return _json(
            _run(
                lambda: {
                    "projects": hub_project.project_list(
                        q=q or None, limit=limit or None
                    )
                }
            )
        )

    @mcp.tool()
    async def project_get(project: str) -> str:
        """Use when the user asks about one SciTeX Hub project (its id, handle, visibility, clone URLs); replaces `scitex-hub project get` and raw HTTP calls to GET /api/v1/hub/projects/{project_id}.

        Args:
            project: owner/slug, a bare slug of your own project, or prj_<uid>.
        """
        return _json(_run(lambda: {"project": hub_project.project_get(project)}))

    @mcp.tool()
    async def project_create(
        name: str,
        description: str = "",
        visibility: str = "private",
    ) -> str:
        """Use when the user asks to create a new SciTeX Hub project or start a new workspace; replaces `scitex-hub project create` CLI invocations and raw HTTP calls to POST /api/v1/hub/projects.

        Args:
            name: Project name, part of the URL like a GitHub repository
                name: letters, digits, -, _ and . only (no spaces or commas).
            description: Optional project description.
            visibility: "private" (default) or "public".
        """
        return _json(
            _run(
                lambda: {
                    "project": hub_project.project_create(
                        name, description=description, visibility=visibility
                    )
                }
            )
        )

    @mcp.tool()
    async def project_update(
        project: str, description: str = "", visibility: str = ""
    ) -> str:
        """Use when the user asks to change a SciTeX Hub project's description or make it public/private; replaces `scitex-hub project update` and raw HTTP calls to PATCH /api/v1/hub/projects/{project_id}.

        Args:
            project: owner/slug, a bare slug of your own project, or prj_<uid>.
            description: New description (empty = unchanged).
            visibility: "public" or "private" (empty = unchanged).
        """
        return _json(
            _run(
                lambda: {
                    "project": hub_project.project_update(
                        project,
                        description=description or None,
                        visibility=visibility or None,
                    )
                }
            )
        )

    @mcp.tool()
    async def project_delete(project: str) -> str:
        """Use when the user asks to delete, remove, or destroy a SciTeX Hub project; replaces `scitex-hub project delete <project>` CLI invocations. WARNING: permanently deletes the project and all its files.

        Args:
            project: owner/slug, a bare slug of your own project, or prj_<uid>.
        """
        return _json(_run(lambda: {"deleted": hub_project.project_delete(project)}))

    @mcp.tool()
    async def project_rename(slug: str, new_name: str) -> str:
        """Use when the user asks to rename a SciTeX Hub project; replaces `scitex-hub project rename`. Renames its URL, Git repository and folder together; the old URL redirects (owner or staff).

        Args:
            slug: Current project slug (or owner/slug).
            new_name: New project name (letters, digits, -, _ and . only).
        """
        return _json(_run(hub_project.project_rename, slug, new_name))

    @mcp.tool()
    async def project_switch(slug: str) -> str:
        """Use when the user asks to switch to a different SciTeX Hub project or open a project page; replaces `scitex-hub project switch <slug>` CLI invocations. Only works on-site (navigates the browser via ui-action).

        Args:
            slug: Project slug to switch to.
        """
        result = _make_request(
            "POST",
            "/llm/api/ui-action/",
            data={"steps": [{"action": "navigate", "url": f"/{slug}/"}]},
        )
        return _json(result)


# EOF
