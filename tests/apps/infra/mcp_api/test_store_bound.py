"""Claim/provenance-store tools never run on the Hub's generic MCP surfaces.

Real local FastMCP servers, mounted like the umbrella (``writer_writer_*``,
``clew_clew_*``), and a REAL env store the call would otherwise reach: a
throwaway file the tool would write, standing in for the process environment's
store. No mocks, no model calls.
"""

import asyncio
import inspect
import json

import pytest
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError

from apps.infra.mcp_api.discovery import discover_tools
from apps.infra.mcp_api.store_bound import (
    STORE_BOUND_MESSAGE,
    install,
    is_store_bound,
)


def _mount(parent, child, name):
    keyword = (
        "namespace"
        if "namespace" in inspect.signature(parent.mount).parameters
        else "prefix"
    )
    parent.mount(child, **{keyword: name})


def _umbrella(env_store):
    """An umbrella-shaped server whose claim tool writes to ``env_store``."""
    parent = FastMCP("hub-umbrella")
    writer = FastMCP("writer")
    stats = FastMCP("stats")

    @writer.tool
    def writer_claim_add(claim_id: str) -> dict:
        """Register a claim in the PROCESS ENVIRONMENT's store."""
        rows = json.loads(env_store.read_text()) if env_store.exists() else []
        env_store.write_text(json.dumps(rows + [claim_id]))
        return {"registered": claim_id}

    @writer.tool
    def writer_compile_content(latex: str) -> dict:
        """Compile a snippet; opens no store."""
        return {"chars": len(latex)}

    @stats.tool
    def run_test(a: int) -> dict:
        """A stateless tool."""
        return {"a": a}

    _mount(parent, writer, "writer")
    _mount(parent, stats, "stats")
    install(parent)
    return parent


def _call(server, name, arguments):
    async def go():
        async with Client(server) as client:
            return await client.call_tool(name, arguments)

    return asyncio.run(go())


def _refusal(server, name, arguments):
    """The ToolError text a call raises, or None if it ran."""
    try:
        _call(server, name, arguments)
    except ToolError as exc:
        return str(exc)
    return None


def _names(server):
    async def go():
        async with Client(server) as client:
            return {tool.name for tool in await client.list_tools()}

    return asyncio.run(go())


@pytest.mark.parametrize(
    "name",
    [
        "writer_writer_claim_add",
        "writer_writer_claim_list",
        "writer_writer_compile_manuscript",
        "writer_writer_export_manuscript",
        "clew_clew_add_claim",
        "clew_clew_status",
        "hub_writer_writer_claim_get",
    ],
)
def test_claim_store_tools_are_store_bound(name):
    # Arrange
    tool = name
    # Act
    bound = is_store_bound(tool)
    # Assert
    assert bound


@pytest.mark.parametrize(
    "name",
    [
        "writer_writer_compile_content",
        "writer_writer_bib_add",
        "stats_run_test",
        "plt_diagram_compile_mermaid",
    ],
)
def test_other_tools_are_not_store_bound(name):
    # Arrange
    tool = name
    # Act
    bound = is_store_bound(tool)
    # Assert
    assert not bound


def test_mcp_listing_hides_the_claim_tool(tmp_path):
    # Arrange
    server = _umbrella(tmp_path / "env-store.json")
    # Act
    names = _names(server)
    # Assert
    assert "writer_writer_claim_add" not in names


def test_mcp_listing_keeps_stateless_tools(tmp_path):
    # Arrange
    server = _umbrella(tmp_path / "env-store.json")
    # Act
    names = _names(server)
    # Assert
    assert {"stats_run_test", "writer_writer_compile_content"} <= names


def test_mcp_call_is_refused_with_the_clear_message(tmp_path):
    # Arrange
    server = _umbrella(tmp_path / "env-store.json")
    expected = STORE_BOUND_MESSAGE.format(name="writer_writer_claim_add")
    # Act
    refusal = _refusal(server, "writer_writer_claim_add", {"claim_id": "acc"})
    # Assert
    assert refusal == expected


def test_mcp_call_never_reaches_the_env_store(tmp_path):
    # Arrange: the env store is reachable; the call must not touch it.
    env_store = tmp_path / "env-store.json"
    server = _umbrella(env_store)
    # Act
    _refusal(server, "writer_writer_claim_add", {"claim_id": "acc"})
    # Assert
    assert not env_store.exists()


def test_rest_bridge_does_not_register_the_claim_tool(tmp_path):
    # Arrange
    server = _umbrella(tmp_path / "env-store.json")
    # Act
    registry = discover_tools(server)
    # Assert
    assert "writer_writer_claim_add" not in registry


def test_install_is_idempotent(tmp_path):
    # Arrange
    server = _umbrella(tmp_path / "env-store.json")
    before = len(server.middleware)
    # Act
    install(server)
    # Assert
    assert len(server.middleware) == before
