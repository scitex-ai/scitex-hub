"""A package's tools get enough time to load on a cold start.

scitex gives each package 8 s by default and leaves a slower one out for the
whole session (seen 2026-12-22: 777 tools instead of 787).
"""

import pytest

from apps.infra.llm_app.assistant import container_client
from apps.workspace.console_app.services import agents_config


@pytest.mark.parametrize("groups", [None, {"SCITEX_MCP_USE_STATS": "1"}])
def test_the_terminals_agents_wait_for_slow_packages(groups):
    # Arrange
    given = groups
    # Act
    config = agents_config._build_mcp_json(given)
    # Assert
    env = config["mcpServers"]["scitex"]["env"]
    assert env["SCITEX_MCP_PEER_TIMEOUT"] == "60"


def test_the_shared_agent_settings_wait_too():
    # Arrange
    build = agents_config._build_agents_json
    # Act
    config = build()
    # Assert
    env = config["mcp"]["servers"]["scitex"]["env"]
    assert env["SCITEX_MCP_PEER_TIMEOUT"] == "60"


def test_the_chats_tool_client_waits_before_it_loads_the_packages():
    # Arrange
    source = container_client.CLIENT_SOURCE
    # Act
    session = source.split("def session_run(", 1)[1]
    # Assert
    assert session.index("SCITEX_MCP_PEER_TIMEOUT") < session.index("in_process_run(")
