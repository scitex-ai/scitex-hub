"""The MCP Tools settings page finds scitex's tool lister (scitex 2.30 moved it)."""

from apps.infra.accounts_app.views.mcp_settings_views import (
    _get_mcp_status,
    tools_reader,
)


def test_tools_reader_finds_the_installed_scitex_lister():
    # Arrange
    import scitex._mcp._compat as current

    # Act
    reader = tools_reader()

    # Assert
    assert reader is current.get_tools_sync


def test_status_never_reports_the_old_module_name():
    # Arrange
    old_name = "scitex._mcp_tools"

    # Act
    status = _get_mcp_status()

    # Assert
    assert old_name not in status["message"]
