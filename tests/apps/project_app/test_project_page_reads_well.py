"""The project page says who can see the project, and its texts read as written."""

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.infra.project_app.models import Project
from apps.infra.project_app.views.projects.detail_helpers import get_readme_content


@pytest.mark.django_db
@pytest.mark.parametrize("visibility", ["private", "public"])
def test_the_project_page_says_who_can_see_the_project(visibility):
    # Arrange
    owner = User.objects.create_user("reads-well")
    Project.objects.create(
        name="paper", slug="paper", owner=owner, visibility=visibility
    )
    client = Client()
    client.force_login(owner)
    # Act
    page = client.get("/reads-well/paper/").content.decode()
    # Assert
    assert f'data-project-visibility="{visibility}"' in page


@pytest.mark.django_db
def test_wrapped_lines_of_a_readme_are_one_paragraph(tmp_path):
    # Arrange
    owner = User.objects.create_user("reads-well")
    project = Project.objects.create(name="paper", slug="paper", owner=owner)
    (tmp_path / "README.md").write_text("One sentence\nover two lines.\n")
    # Act
    _source, html = get_readme_content(tmp_path, project, owner)
    # Assert
    assert html == "<p>One sentence\nover two lines.</p>"
