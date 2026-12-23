"""The header of a project's pages states only numbers it knows.

Its ticket pages said "0 Branches, 0 Tags" beside a selected branch
(2026-12-23): most pages do not count branches, and tags were never counted.
"""

import re

import pytest
from django.contrib.auth.models import User
from django.template.loader import render_to_string

from apps.infra.project_app.models import Project

HEADER = "project_app/repository/browse_partials/browse_header.html"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "known, shown",
    [
        ({}, ["Branches", "Tags"]),
        ({"branches": ["main"]}, ["1 Branch", "Tags"]),
        ({"branches": ["main", "develop"]}, ["2 Branches", "Tags"]),
    ],
)
def test_the_header_states_only_known_numbers(known, shown):
    # Arrange
    owner = User.objects.create_user("header-owner")
    project = Project.objects.create(
        name="study", slug="study", description="", owner=owner
    )
    # Act
    html = render_to_string(HEADER, {"project": project, "user": owner, **known})
    links = re.findall(r'class="repo-branch-count-link">(.*?)</a>', html, re.S)
    # Assert
    assert [" ".join(re.sub(r"<[^>]+>", " ", x).split()) for x in links] == shown
