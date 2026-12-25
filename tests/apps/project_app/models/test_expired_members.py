"""An expired membership counts nowhere, whichever list or check is asked."""

from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.test import RequestFactory
from django.utils import timezone

from apps.infra.hub_api._projects import role
from apps.infra.project_app.models import Project, ProjectMembership
from apps.infra.project_app.services.project_scope import accessible_projects
from apps.infra.project_app.services.project_tree_ui import is_my_project, nav_projects
from apps.infra.search_app.header_search import _member_project_ids
from apps.workspace.console_app.services.jupyter_lab import _access


def _sidebar(user):
    request = RequestFactory().get("/")
    request.user = user
    return nav_projects(request)


#: What each list or check says about a private project the user is a member of.
ASKED = {
    "api list": lambda user, project: project in accessible_projects(user),
    "manager": lambda user, project: project in Project.objects.for_user(user),
    "role": lambda user, project: role(project, user) != "viewer",
    "sidebar": lambda user, project: project in _sidebar(user),
    "my project": lambda user, project: is_my_project(user, project),
    "search": lambda user, project: (
        project.pk in _member_project_ids(user).values_list("project_id", flat=True)
    ),
    "notebook": lambda user, project: _access.has_project_access(user, project),
}


@pytest.fixture
def member_until(db, settings):
    settings.SCITEX_HUB_JUPYTER_OWNER_ONLY = False

    def make(hours):
        owner = User.objects.create_user("exp-owner")
        guest = User.objects.create_user("exp-guest")
        project = Project.objects.create(
            name="shared", slug="shared", owner=owner, visibility="private"
        )
        until = None if hours is None else timezone.now() + timedelta(hours=hours)
        ProjectMembership.objects.create(
            project=project, user=guest, permission_level="read", expires_at=until
        )
        return guest, project

    return make


@pytest.mark.parametrize("asked", ASKED)
@pytest.mark.parametrize("hours, counts", [(None, True), (1, True), (-1, False)])
def test_a_membership_counts_until_it_expires(member_until, asked, hours, counts):
    # Arrange
    guest, project = member_until(hours)
    # Act
    answer = ASKED[asked](guest, project)
    # Assert
    assert answer is counts
