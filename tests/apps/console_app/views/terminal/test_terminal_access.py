"""A project terminal opens for the owner only.

The terminal runs in the OWNER's allocation (owner's compute uid, owner's
whole user directory). A collaborator's shell there would act as the owner,
so it is refused with a plain message. Real users and projects in the test
database.
"""

import pytest
from django.contrib.auth.models import AnonymousUser, User

from apps.infra.project_app.models import Project, ProjectMembership
from apps.workspace.console_app.views.terminal.consumer import (
    ACCESS_MESSAGES,
    terminal_access,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def shared_project():
    owner = User.objects.create_user("t_owner")
    project = Project.objects.create(owner=owner, name="Shared", slug="shared")
    member = User.objects.create_user("t_member")
    ProjectMembership.objects.create(project=project, user=member)
    return project, owner, member


def test_the_owner_gets_a_terminal(shared_project):
    # Arrange
    project, owner, _ = shared_project
    # Act
    access = terminal_access(owner, project)
    # Assert
    assert access == "owner"


def test_a_collaborator_is_refused(shared_project):
    # Arrange
    project, _, member = shared_project
    # Act
    access = terminal_access(member, project)
    # Assert
    assert access == "collaborator"


def test_a_stranger_is_refused(shared_project):
    # Arrange
    project, _, _ = shared_project
    stranger = User.objects.create_user("t_stranger")
    # Act
    access = terminal_access(stranger, project)
    # Assert
    assert access == "none"


def test_an_anonymous_visitor_is_refused(shared_project):
    # Arrange
    project, _, _ = shared_project
    # Act
    access = terminal_access(AnonymousUser(), project)
    # Assert
    assert access == "none"


def test_the_collaborator_message_names_no_internals():
    # Arrange
    internals = ("uid", "allocation", "slurm", "/home/", "/app/")
    # Act
    message = ACCESS_MESSAGES["collaborator"].lower()
    # Assert
    assert [w for w in internals if w in message] == []
