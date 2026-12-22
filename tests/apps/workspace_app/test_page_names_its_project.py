"""A page opened for a project says which one, also without side panes."""

import pytest
from django.test import RequestFactory

from apps.infra.project_app.models import Project
from apps.infra.workspace_app.context_processors import _linked_project


@pytest.fixture
def project(django_user_model):
    owner = django_user_model.objects.create_user(username="reader")
    return Project.objects.create(name="lab", slug="lab", owner=owner)


def _named(user, key):
    request = RequestFactory().get("/apps/writer/", {"project": key} if key else {})
    request.user = user
    return _linked_project(request)


@pytest.mark.django_db
@pytest.mark.parametrize("name", ["reader/lab", "lab"])
def test_a_short_name_means_the_same_project(project, name):
    # Arrange
    user = project.owner
    # Act
    found = _named(user, name)
    # Assert
    assert found == project


@pytest.mark.django_db
def test_another_person_s_project_is_not_named(project, django_user_model):
    # Arrange
    stranger = django_user_model.objects.create_user(username="stranger")
    # Act
    found = _named(stranger, "reader/lab")
    # Assert
    assert found is None


@pytest.mark.django_db
def test_no_project_in_the_address_names_none(project):
    # Arrange
    user = project.owner
    # Act
    found = _named(user, "")
    # Assert
    assert found is None
