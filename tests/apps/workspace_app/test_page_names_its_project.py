"""A page opened for a project says which one, also without side panes."""

import pytest
from django.test import RequestFactory
from django.urls import resolve

from apps.infra.project_app.models import Project
from apps.infra.workspace_app.context_processors import (
    linked_project,
    workspace_context,
)


@pytest.fixture
def project(django_user_model):
    owner = django_user_model.objects.create_user(username="reader")
    return Project.objects.create(name="lab", slug="lab", owner=owner)


def _named(user, key):
    request = RequestFactory().get("/apps/writer/", {"project": key} if key else {})
    request.user = user
    return linked_project(request)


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


def _page(user, path):
    request = RequestFactory().get(path)
    request.user = user
    request.session = {}
    request.resolver_match = resolve(path)
    return request


@pytest.fixture
def used_last(project):
    """Another project of the same person, chosen before."""
    other = Project.objects.create(name="other", slug="other", owner=project.owner)
    profile = project.owner.profile
    profile.last_active_repository = other
    profile.save()
    return other


@pytest.mark.django_db
@pytest.mark.parametrize("page", ["", "review/", "issues/"])
def test_a_project_s_own_page_names_it_not_the_one_used_last(project, used_last, page):
    # Arrange
    request = _page(project.owner, f"/reader/lab/{page}")
    # Act
    named = workspace_context(request)["page_project"]
    # Assert
    assert named == project


@pytest.mark.django_db
def test_a_page_without_a_project_names_the_one_used_last(project, used_last):
    # Arrange
    request = _page(project.owner, "/new/")
    # Act
    named = workspace_context(request)["page_project"]
    # Assert
    assert named == used_last


@pytest.mark.django_db
def test_no_project_in_the_address_names_none(project):
    # Arrange
    user = project.owner
    # Act
    found = _named(user, "")
    # Assert
    assert found is None
