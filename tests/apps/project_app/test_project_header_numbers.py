"""The header of a project's pages offers no page that does not exist.

It linked to pages of all branches and all tags, which were never made (404), and
said "0 Branches, 0 Tags" beside a selected branch (2026-12-23).
"""

import re

import pytest
from django.contrib.auth.models import User
from django.template.loader import render_to_string

from apps.infra.project_app.models import Project

HEADER = "project_app/repository/browse_partials/browse_header.html"


@pytest.mark.django_db
@pytest.mark.parametrize("known", [{}, {"branches": ["main", "develop"]}])
def test_the_header_links_to_no_list_of_branches_or_tags(known):
    # Arrange
    owner = User.objects.create_user("header-owner")
    project = Project.objects.create(
        name="study", slug="study", description="", owner=owner
    )
    # Act
    html = render_to_string(HEADER, {"project": project, "user": owner, **known})
    # Assert
    assert re.findall(r'href="[^"]*/(?:branches|tags)/?"', html) == []
