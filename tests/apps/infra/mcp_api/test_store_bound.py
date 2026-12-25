"""Which MCP tools are store-bound, and the refusals that need no database.

Real local FastMCP servers mounted like the umbrella (``writer_writer_*``,
``clew_clew_*``) with the Hub middleware installed. No mocks, no model calls.
The project-store behaviour (own project, foreign project, no store, env store
never used) is in ``test_project_store_tools.py``.
"""

import asyncio
import inspect
import json
import os
from importlib.metadata import version
from types import SimpleNamespace

import pytest
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError
from packaging.version import Version

from apps.infra.mcp_api.discovery import discover_tools
from apps.infra.mcp_api.store_bound import (
    PROJECT_NOT_FOUND_MESSAGE,
    RERUN_REFUSED_MESSAGE,
    SELF_HTTP_REFUSED_MESSAGE,
    caller_scope,
    install,
    is_always_refused,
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
    """An umbrella-shaped server whose tools write to ``env_store``."""
    parent = FastMCP("hub-umbrella")
    writer = FastMCP("writer")
    clew = FastMCP("clew")
    stats = FastMCP("stats")

    def _write(entry):
        rows = json.loads(env_store.read_text()) if env_store.exists() else []
        env_store.write_text(json.dumps(rows + [entry]))

    @writer.tool
    def writer_claim_add(claim_id: str) -> dict:
        """Register a claim in the PROCESS ENVIRONMENT's store."""
        _write(claim_id)
        return {"registered": claim_id}

    @writer.tool
    def writer_compile_content(latex_content: str) -> dict:
        """Say in whose name this compile would wait."""
        from scitex_writer._compile._slot_queue import current_person

        return {"person": current_person()}

    @clew.tool
    def clew_rerun_dag(targets: str) -> dict:
        """Re-execute recorded scripts."""
        _write(targets)
        return {"rerun": targets}

    @stats.tool
    def run_test(a: int) -> dict:
        """A stateless tool."""
        return {"a": a}

    _mount(parent, writer, "writer")
    _mount(parent, clew, "clew")
    _mount(parent, stats, "stats")
    install(parent)
    return parent


def _refusal(server, name, arguments):
    """The ToolError text a call raises, or None if it ran."""

    async def go():
        async with Client(server) as client:
            await client.call_tool(name, arguments)

    try:
        asyncio.run(go())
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
        "writer_writer_compile_manuscript",
        "writer_writer_export_manuscript",
        "clew_clew_add_claim",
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
    ["writer_writer_compile_content", "writer_writer_bib_add", "stats_run_test"],
)
def test_other_tools_are_not_store_bound(name):
    # Arrange
    tool = name
    # Act
    bound = is_store_bound(tool)
    # Assert
    assert not bound


def test_rerun_tools_are_always_refused():
    # Arrange
    tool = "clew_clew_rerun_claims"
    # Act
    refused = is_always_refused(tool)
    # Assert
    assert refused


def test_listing_keeps_the_claim_tool(tmp_path):
    # Arrange
    server = _umbrella(tmp_path / "env-store.json")
    # Act
    names = _names(server)
    # Assert
    assert "writer_writer_claim_add" in names


def test_listing_hides_rerun_tools(tmp_path):
    # Arrange
    server = _umbrella(tmp_path / "env-store.json")
    # Act
    names = _names(server)
    # Assert
    assert "clew_clew_rerun_dag" not in names


def test_rerun_call_is_refused_with_its_message(tmp_path):
    # Arrange
    server = _umbrella(tmp_path / "env-store.json")
    expected = RERUN_REFUSED_MESSAGE.format(name="clew_clew_rerun_dag")
    # Act
    refusal = _refusal(server, "clew_clew_rerun_dag", {"targets": "x"})
    # Assert
    assert refusal == expected


@pytest.fixture
def slots():
    before = os.environ.get("SCITEX_WRITER_COMPILE_SLOTS")
    os.environ["SCITEX_WRITER_COMPILE_SLOTS"] = "/slots/1:/slots/2"
    yield
    os.environ.pop("SCITEX_WRITER_COMPILE_SLOTS")
    if before is not None:
        os.environ["SCITEX_WRITER_COMPILE_SLOTS"] = before


@pytest.mark.skipif(
    Version(version("scitex-writer")) < Version("2.60.0"),
    reason="scitex-writer 2.60.0 is the first that asks whose compile it is",
)
def test_a_snippet_is_compiled_in_the_name_of_the_caller(tmp_path, slots):
    # Arrange
    server = _umbrella(tmp_path / "env-store.json")

    async def go():
        with caller_scope(SimpleNamespace(pk=7), None):
            async with Client(server) as client:
                return await client.call_tool(
                    "writer_writer_compile_content", {"latex_content": "x"}
                )

    # Act
    answer = asyncio.run(go())
    # Assert
    assert answer.data == {"person": "user:7"}


def test_call_without_a_caller_is_refused_existence_blind(tmp_path):
    # Arrange: no REST caller and no HTTP request -> nobody to authorize.
    server = _umbrella(tmp_path / "env-store.json")
    # Act
    refusal = _refusal(server, "writer_writer_claim_add", {"claim_id": "acc"})
    # Assert
    assert refusal == PROJECT_NOT_FOUND_MESSAGE


def test_refused_call_never_reaches_the_env_store(tmp_path):
    # Arrange
    env_store = tmp_path / "env-store.json"
    server = _umbrella(env_store)
    # Act
    _refusal(server, "writer_writer_claim_add", {"claim_id": "acc"})
    # Assert
    assert not env_store.exists()


def test_stateless_tools_run_unchanged(tmp_path):
    # Arrange
    server = _umbrella(tmp_path / "env-store.json")
    # Act
    refusal = _refusal(server, "stats_run_test", {"a": 1})
    # Assert
    assert refusal is None


def test_rest_bridge_registers_the_claim_tool(tmp_path):
    # Arrange
    server = _umbrella(tmp_path / "env-store.json")
    # Act
    registry = discover_tools(server)
    # Assert
    assert "writer_writer_claim_add" in registry


def test_rest_bridge_does_not_register_rerun_tools(tmp_path):
    # Arrange
    server = _umbrella(tmp_path / "env-store.json")
    # Act
    registry = discover_tools(server)
    # Assert
    assert "clew_clew_rerun_dag" not in registry


def test_install_is_idempotent(tmp_path):
    # Arrange
    server = _umbrella(tmp_path / "env-store.json")
    before = len(server.middleware)
    # Act
    install(server)
    # Assert
    assert len(server.middleware) == before


# --- Every writer claim/compile tool name form is bound or refused ----------
# Card hub-mcp-api-writer-compile-name-gap-20261204: the Hub's own HTTP-client
# tools (hub_api_writer_compile / cloud_api_writer_compile) escaped the store
# binding. The names below are enumerated from the REAL tool sets (scitex-writer
# MCP server, the Hub's api tools), in every mount form the umbrella uses.

_MOUNT_FORMS = ("{}", "writer_{}", "hub_writer_{}", "cloud_writer_{}")


def _tool_names(server):
    async def go():
        async with Client(server) as client:
            return [tool.name for tool in await client.list_tools()]

    return asyncio.run(go())


def _writer_claim_compile_names():
    from scitex_writer._mcp_server import mcp as writer_server

    leaf = [
        name
        for name in _tool_names(writer_server)
        if any(word in name for word in ("claim", "compile", "export"))
        and name != "writer_compile_content"
    ]
    return [form.format(name) for name in leaf for form in _MOUNT_FORMS]


def _hub_api_writer_names():
    from scitex_hub._mcp_tools.api import register_api_tools

    server = FastMCP("hub-api-tools")
    register_api_tools(server)
    leaf = [n for n in _tool_names(server) if n.startswith("api_writer_")]
    return [f"{mount}{name}" for name in leaf for mount in ("", "hub_", "cloud_")]


@pytest.mark.parametrize("name", _writer_claim_compile_names())
def test_every_writer_claim_compile_tool_is_bound_or_refused(name):
    # Arrange
    tool = name
    # Act
    covered = is_store_bound(tool) or is_always_refused(tool)
    # Assert
    assert covered


@pytest.mark.parametrize("name", _hub_api_writer_names())
def test_hub_api_writer_tools_are_refused_in_process(name):
    # Arrange
    tool = name
    # Act
    refused = is_always_refused(tool)
    # Assert
    assert refused


def test_hub_api_writer_compile_call_is_refused_with_its_message(tmp_path):
    # Arrange
    parent = FastMCP("hub-umbrella")
    hub = FastMCP("hub")

    @hub.tool
    def api_writer_compile(project_id: str) -> dict:
        """Calls the Hub's HTTP API with the server's credentials."""
        (tmp_path / "called").write_text(project_id)
        return {"started": project_id}

    _mount(parent, hub, "hub")
    install(parent)
    expected = SELF_HTTP_REFUSED_MESSAGE.format(name="hub_api_writer_compile")
    # Act
    refusal = _refusal(parent, "hub_api_writer_compile", {"project_id": "a/b"})
    # Assert
    assert refusal == expected


def test_writer_endpoint_targets_the_editor_api():
    # Arrange
    from scitex_hub._mcp_tools.api import writer_endpoint

    # Act
    path = writer_endpoint("compile", "alice/my paper")
    # Assert
    assert path == "/apps/writer/api/compile?project=alice/my%20paper"
