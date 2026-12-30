#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MCP (Model Context Protocol) endpoint definitions."""

MCP_CATEGORY = {
    "name": "MCP Server",
    "description": (
        "SciTeX Model Context Protocol server — connect Claude Desktop, Claude Code, "
        "or any MCP-compatible AI client. Any API key works; its permissions decide "
        "which tools appear."
    ),
    "base_path": "/api/v1/mcp",
    "auth_required": True,
    "endpoints": [
        {
            "method": "POST",
            "path": "",
            "name": "MCP Streamable-HTTP",
            "description": (
                "Streamable-HTTP transport. Every operation of the Web API is a tool. "
                "Add an Authorization: Bearer <key> header."
            ),
            "params": [],
            "response_fields": [],
            "response_example": {},
        },
    ],
}
