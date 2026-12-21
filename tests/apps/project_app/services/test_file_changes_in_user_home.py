"""``in_user_home``: is a project where the user's allocation can see it?

WHY THIS TEST EXISTS. The user's SLURM allocation runs an instance that
mounts ONLY the user's home (``data/users/<user>`` at ``/home/<user>``).
Callers attached to it whenever the requester was the project's owner, but
an organisation's project lives under ``data/organizations/<org>/proj``,
outside every home, so the instance could not see the folder.

Real users, organisations, projects and folders.
"""

from __future__ import annotations

import uuid

import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings

from apps.infra.organizations_app.models import Organization
from apps.infra.project_app.models import Project, ProjectMembership
from apps.infra.project_app.services.file_changes import in_user_home

pytestmark = pytest.mark.django_db
User = get_user_model()


@pytest.fixture
def base(tmp_path):
    with override_settings(BASE_DIR=tmp_path):
        yield tmp_path


def _user():
    return User.objects.create_user(f"home-{uuid.uuid4().hex[:10]}")


def _own_project(base, user):
    project = Project.objects.create(name="lab", slug="lab", owner=user)
    (base / "data" / "users" / user.username / "proj" / "lab").mkdir(parents=True)
    return project


def _org_project(base, user):
    org = Organization.objects.create(
        name=f"Lab {user.username}", slug=f"lab-{user.username}"
    )
    project = Project.objects.create(name="lab", slug="lab", owner=user, org_owner=org)
    (base / "data" / "organizations" / org.slug / "proj" / "lab").mkdir(parents=True)
    return project


def test_an_own_personal_project_is_in_the_user_s_home(base):
    # Arrange
    user = _user()
    project = _own_project(base, user)
    # Act
    inside = in_user_home(project, user)
    # Assert
    assert inside is True


def test_an_organisation_s_project_is_not_in_its_owner_s_home(base):
    # Arrange
    user = _user()
    project = _org_project(base, user)
    # Act
    inside = in_user_home(project, user)
    # Assert
    assert inside is False


def test_a_collaborator_s_project_is_not_in_the_collaborator_s_home(base):
    # Arrange: the member also has a project of the same slug in their home.
    project = _own_project(base, _user())
    member = _user()
    ProjectMembership.objects.create(
        project=project, user=member, permission_level="write"
    )
    _own_project(base, member)
    # Act
    inside = in_user_home(project, member)
    # Assert
    assert inside is False


def test_a_remote_project_is_not_in_its_owner_s_home(base):
    # Arrange
    user = _user()
    project = _own_project(base, user)
    project.project_type = "remote"
    # Act
    inside = in_user_home(project, user)
    # Assert
    assert inside is False


def test_an_own_project_without_a_folder_is_not_in_the_home(base):
    # Arrange
    user = _user()
    project = Project.objects.create(name="gone", slug="gone", owner=user)
    # Act
    inside = in_user_home(project, user)
    # Assert
    assert inside is False


def test_a_folder_other_than_the_home_one_is_not_in_the_home(base):
    # Arrange
    user = _user()
    project = _own_project(base, user)
    elsewhere = base / "elsewhere" / "lab"
    # Act
    inside = in_user_home(project, user, elsewhere)
    # Assert
    assert inside is False
