"""Project name checks agree from forms and APIs down to the name validator."""

import json

import pytest
from django.contrib.auth.models import User
from django.test import RequestFactory

from apps.infra.project_app.models import Project
from apps.infra.project_app.views.api.name_availability import api_check_name_availability
from apps.infra.project_app.views.api.project_crud import api_project_create


@pytest.mark.parametrize("name", ["a b", "a,b", "a\tb", "a\n", " a", "a ", "実験", "a" * 101])
def test_repository_name_rejects_disallowed_characters_and_length(name):
    # Arrange / Act
    valid, _ = Project.validate_repository_name(name)
    # Assert
    assert not valid


@pytest.mark.parametrize("name", ["A", "my-project_1.0", "a" * 100])
def test_repository_name_accepts_github_style_names(name):
    # Arrange / Act
    valid, _ = Project.validate_repository_name(name)
    # Assert
    assert valid


def test_project_create_and_availability_reject_the_same_name():
    # Arrange
    factory = RequestFactory()
    name = "Record Forward, Verify Backward"
    check = factory.get("/name", {"name": name})
    create = factory.post("/create", {"name": name}, content_type="application/json")
    check.user = create.user = User(username="fixture")

    # Act
    availability = json.loads(api_check_name_availability(check).content)
    response = api_project_create(create)

    # Assert
    assert (availability["available"], response.status_code) == (False, 400)
