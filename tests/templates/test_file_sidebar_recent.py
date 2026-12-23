"""The "Recent" part of the file sidebar is open when the page arrives."""

import re
from pathlib import Path

TEMPLATE = (
    Path(__file__).resolve().parents[2]
    / "templates/global_base_partials/workspace_worktree_pane.html"
)


def test_recent_arrives_open():
    # Arrange
    html = TEMPLATE.read_text(encoding="utf-8")
    # Act
    classes = re.search(r'class="([^"]*ws-repo-monitor-area[^"]*)"', html)[1].split()
    # Assert
    assert "collapsed" not in classes
