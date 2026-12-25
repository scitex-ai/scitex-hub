#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: apps/llm_app/services/mcp_client.py

"""
Thin MCP client that runs scitex tools in-process (no separate container).

The tools live in :mod:`.mcp_tools`, the loops in :mod:`.mcp_tool_loop` and
:mod:`.mcp_tool_loop_streaming`; this module keeps the public names in one place.
"""

from __future__ import annotations

from .mcp_tool_loop import run_tool_loop
from .mcp_tool_loop_streaming import run_tool_loop_streaming
from .mcp_tools import (
    MAX_TOOL_ROUNDS,
    build_tool_result_message,
    execute_tool_call,
    load_openai_tools,
    turn_tools,
)

__all__ = [
    "MAX_TOOL_ROUNDS",
    "build_tool_result_message",
    "execute_tool_call",
    "load_openai_tools",
    "run_tool_loop",
    "run_tool_loop_streaming",
    "turn_tools",
]


# EOF
