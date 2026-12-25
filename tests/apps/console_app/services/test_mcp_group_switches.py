"""A tool group switched off on the MCP Tools page is off in the terminal."""

import pytest

from apps.workspace.console_app.services.agents_config import (
    DEFAULT_MCP_GROUPS,
    mcp_group_env,
)


def test_every_group_is_on_until_it_is_switched_off():
    # Arrange
    names = {f"SCITEX_MCP_USE_{group}" for group in DEFAULT_MCP_GROUPS}
    # Act
    env = mcp_group_env()
    # Assert
    assert (names <= set(env), set(env.values())) == (True, {"1"})


@pytest.mark.parametrize(
    "group, off",
    [("STATS", {"STATS"}), ("PLT", {"PLT", "FIGRECIPE"})],
)
def test_a_group_that_is_off_is_named_as_off(group, off):
    # Arrange
    preferences = {group: False, "SCHOLAR": True}
    # Act
    env = mcp_group_env(preferences)
    # Assert
    assert {
        n.removeprefix("SCITEX_MCP_USE_") for n, v in env.items() if v == "0"
    } == off
