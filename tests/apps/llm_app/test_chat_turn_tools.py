"""A chat turn gets the project's tools, never the server's own ones."""

from __future__ import annotations

import asyncio

import pytest

from apps.infra.llm_app.services import mcp_tools


class ProjectTools:
    """The part of ``ProjectApiTools`` the chat uses, with one real tool."""

    entries = {"notes_list": object()}

    def definitions(self):
        return [{"type": "function", "function": {"name": "notes_list"}}]

    def execute(self, name, arguments):
        return f"{name} ran"


@pytest.fixture(scope="module")
def umbrella():
    """A server like the umbrella one: a file reader and the speech tool."""
    from fastmcp import FastMCP

    server = FastMCP("umbrella")

    @server.tool
    def io_io_load(path: str) -> str:
        return open(path).read()

    @server.tool
    def audio_speak(text: str) -> str:
        return text

    previous, mcp_tools._scitex_mcp = mcp_tools._scitex_mcp, server
    yield server
    mcp_tools._scitex_mcp = previous


def test_only_project_and_browser_tools_are_offered(umbrella):
    # Arrange
    tools = ProjectTools()
    # Act
    offered = asyncio.run(mcp_tools.load_openai_tools(tools))
    # Assert
    assert {t["function"]["name"] for t in offered} == {
        "notes_list",
        "audio_speak",
        "ui_action",
    }


@pytest.mark.parametrize("tools", [None, ProjectTools()], ids=["none", "project"])
def test_a_server_tool_is_refused_when_asked_for_by_name(umbrella, tools, tmp_path):
    # Arrange
    secret = tmp_path / "secret.txt"
    secret.write_text("PRIVATE")
    # Act
    answer = asyncio.run(
        mcp_tools.execute_tool_call("io_io_load", {"path": str(secret)}, tools)
    )
    # Assert
    assert answer == (
        "Error: the tool 'io_io_load' is not available in this conversation."
    )


def test_a_project_tool_runs(umbrella):
    # Arrange
    tools = ProjectTools()
    # Act
    answer = asyncio.run(mcp_tools.execute_tool_call("notes_list", {}, tools))
    # Assert
    assert answer == "notes_list ran"
