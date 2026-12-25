"""The Hub file browser names paths in the project owner's workspace."""

from types import SimpleNamespace

import pytest
from django.template.loader import render_to_string


@pytest.mark.parametrize("template", ["browse_content", "file_content"])
@pytest.mark.parametrize(
    ("viewer_id", "expected_path"),
    [(1, "~/proj/regional-survey"), (2, "/home/report-owner/proj/regional-survey")],
)
def test_workspace_breadcrumb_shows_logical_project_path(
    rf, template, viewer_id, expected_path
):
    # Arrange
    project = SimpleNamespace(
        owner_id=1,
        owner=SimpleNamespace(username="report-owner"),
        slug="regional-survey",
    )
    request = rf.get("/")
    request.user = SimpleNamespace(pk=viewer_id)
    context = {
        "request": request,
        "project": project,
        "breadcrumbs": [{"name": "figures", "path": "figures"}],
    }

    # Act
    html = render_to_string(
        f"my_projects_app/partials/{template}.html", context
    )

    # Assert
    assert {
        "visible root": f">{expected_path}</a>" in html,
        "root navigation stays project-relative": 'data-hub-path=""' in html,
        "subfolder navigation stays project-relative": 'data-hub-path="figures"' in html,
    } == {
        "visible root": True,
        "root navigation stays project-relative": True,
        "subfolder navigation stays project-relative": True,
    }
