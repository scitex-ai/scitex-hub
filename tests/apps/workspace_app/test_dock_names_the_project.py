"""An app's own page (Writer, Scholar) gets a dock that names its project."""

import pytest
from django.http import HttpResponse
from django.test import RequestFactory

from apps.infra.project_app.models import Project
from apps.infra.workspace_app.middleware_site_dock import inject_dock

NAMED = 'data-active-project-key="reader/lab"'


@pytest.fixture
def project(django_user_model):
    owner = django_user_model.objects.create_user(username="reader")
    return Project.objects.create(name="lab", slug="lab", owner=owner)


def _page(user, query):
    request = RequestFactory().get("/apps/writer/", query)
    request.user = user
    response = HttpResponse("<html><body>own page</body></html>")
    inject_dock(request, response)
    return response.content.decode()


@pytest.mark.django_db
@pytest.mark.parametrize("name", ["lab", "reader/lab"])
def test_the_dock_names_the_project_of_the_address(project, name):
    # Arrange
    user = project.owner
    # Act
    page = _page(user, {"project": name})
    # Assert
    assert NAMED in page


@pytest.mark.django_db
def test_the_dock_does_not_name_another_person_s_project(project, django_user_model):
    # Arrange
    stranger = django_user_model.objects.create_user(username="stranger")
    # Act
    page = _page(stranger, {"project": "reader/lab"})
    # Assert
    assert ("data-site-dock" in page, NAMED in page) == (True, False)
