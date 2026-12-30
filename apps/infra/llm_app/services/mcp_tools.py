"""The tools of a chat turn: definitions, conversion, execution.

FastMCP's Client(mcp_instance) uses in-memory transport: zero network overhead.
"""

from __future__ import annotations

import json
import logging
from typing import Any

logger = logging.getLogger(__name__)

# Maximum number of tool-call round-trips before forcing a text reply
MAX_TOOL_ROUNDS = 10

# Lazy-loaded scitex MCP instance (avoids import-time side effects at startup)
_scitex_mcp = None


def _get_mcp():
    global _scitex_mcp
    if _scitex_mcp is None:
        from scitex.mcp_server import mcp

        _scitex_mcp = mcp
    return _scitex_mcp


def _mcp_tool_to_openai(tool) -> dict[str, Any]:
    """Convert an mcp.types.Tool to OpenAI function-calling format."""
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description or "",
            "parameters": tool.inputSchema or {"type": "object", "properties": {}},
        },
    }


_UI_ACTION_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "ui_action",
        "description": (
            "Drive the browser UI to give the user a live demo or tutorial. "
            "Use this when the user asks how to use a feature or requests a walkthrough. "
            "Supported actions: navigate (go to URL), highlight (focus an element with optional message), "
            "scroll (scroll element into view), fill (type into an input), click (click an element), "
            "clear (remove all highlights). Steps execute sequentially with delay_ms between each. "
            "navigate opens pages of this site only and ends the steps. "
            "The user is asked in the page before every click and fill, and may say no. "
            "Fields for passwords, codes, payments and typed confirmations, and the buttons "
            "beside them, are left to the user: highlight them instead."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "steps": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "action": {
                                "type": "string",
                                "enum": [
                                    "navigate",
                                    "highlight",
                                    "scroll",
                                    "fill",
                                    "click",
                                    "clear",
                                ],
                            },
                            "url": {
                                "type": "string",
                                "description": "For navigate: destination URL (e.g. /scholar/)",
                            },
                            "selector": {
                                "type": "string",
                                "description": "CSS selector for the target element",
                            },
                            "message": {
                                "type": "string",
                                "description": "For highlight: tooltip message to display",
                            },
                            "value": {
                                "type": "string",
                                "description": "For fill: text to type into the input",
                            },
                            "position": {
                                "type": "string",
                                "enum": ["top", "bottom", "left", "right"],
                                "description": "Tooltip position relative to element",
                            },
                        },
                        "required": ["action"],
                    },
                },
                "delay_ms": {
                    "type": "integer",
                    "description": "Milliseconds between steps (default: 900)",
                },
            },
            "required": ["steps"],
        },
    },
}


#: Tools of the umbrella server that the browser carries out; the server never
#: runs them (``mcp_tool_loop_streaming``).
BROWSER_TOOLS = frozenset({"audio_speak"})


async def load_openai_tools(project_tools=None) -> list[dict[str, Any]]:
    """The tools a chat turn may use (OpenAI format).

    The umbrella MCP server runs in this process and its tools take any path the
    process can open, so only superusers reach it (``/mcp``, ``/api/v1/tools``).
    A chat turn gets the project's own tools, which act as the signed-in user,
    and the tools the browser carries out.
    """
    from fastmcp import Client

    async with Client(_get_mcp()) as client:
        mcp_tools = await client.list_tools()
    tools = [_mcp_tool_to_openai(t) for t in mcp_tools if t.name in BROWSER_TOOLS]
    if project_tools is not None:
        tools.extend(project_tools.definitions())
    tools.append(_UI_ACTION_TOOL)
    return tools


async def execute_tool_call(
    name: str, arguments: dict[str, Any], project_tools=None
) -> str:
    """Run one of the project's tools; any other name is refused."""
    if project_tools is None or name not in project_tools.entries:
        logger.warning("Refused a tool that is not one of the project's: %s", name)
        return f"Error: the tool {name!r} is not available in this conversation."
    from asgiref.sync import sync_to_async

    return await sync_to_async(project_tools.execute)(name, arguments)


def build_tool_result_message(tool_call, result_text: str) -> dict[str, Any]:
    """Build an OpenAI-format tool result message."""
    return {
        "role": "tool",
        "tool_call_id": tool_call.id,
        "content": result_text,
    }


async def turn_tools(user, request, app_name: str):
    """The tools one turn offers, and the project tools among them.

    ``([], None)`` when *user* chose chat only: the model is offered nothing,
    and the loop refuses any call it makes anyway.
    """
    from asgiref.sync import sync_to_async

    from apps.infra.llm_app.assistant.chat_only import chat_only

    from .project_api_tools import project_api_tools

    if await sync_to_async(chat_only)(user):
        return [], None
    scoped_tools = await sync_to_async(project_api_tools)(request, app_name)
    return await load_openai_tools(scoped_tools), scoped_tools


# EOF
