"""Former console pages lead to their successor or say that they are gone."""

import uuid

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from apps.workspace.console_app.models import CodeExecutionJob

pytestmark = pytest.mark.django_db

GONE = [
    "features",
    "analysis",
    "templates",
    "jobs",
    "notebooks",
    "environments",
    "workflows",
    "visualizations",
    "generate_visualization",
    "process_data_visualization",
    "create_research_report",
]


@pytest.mark.parametrize("name", GONE)
def test_a_browser_gets_a_page_that_leads_to_the_console(client, name):
    # Arrange
    address = reverse(f"console_app:{name}")
    # Act
    response = client.get(address, headers={"accept": "text/html,*/*;q=0.8"})
    # Assert
    assert (
        response.status_code,
        b"This page no longer exists" in response.content,
    ) == (
        410,
        True,
    )


@pytest.mark.parametrize("name", GONE)
def test_a_program_gets_json(client, name):
    # Arrange
    address = reverse(f"console_app:{name}")
    # Act
    response = client.post(address, headers={"accept": "*/*"})
    # Assert
    assert (response.status_code, response.json()["success"]) == (410, False)


@pytest.mark.parametrize(
    ("name", "successor"),
    [("editor", "/apps/console/"), ("pricing", "/pricing/")],
)
def test_a_page_with_a_successor_leads_there(client, name, successor):
    # Arrange
    address = reverse(f"console_app:{name}")
    # Act
    response = client.get(address)
    # Assert
    assert (response.status_code, response["Location"]) == (302, successor)


def _status_of(client, job_id):
    return client.get(reverse("console_app:api_job_status", args=[job_id]))


def test_the_status_of_an_own_job_can_be_read(client):
    # Arrange
    user = User.objects.create_user(username="job-owner")
    job = CodeExecutionJob.objects.create(user=user, execution_type="script")
    client.force_login(user)
    # Act
    response = _status_of(client, job.job_id)
    # Assert
    assert (response.status_code, response.json()["status"]) == (200, job.status)


def test_the_status_of_an_unknown_job_is_not_found(client):
    # Arrange
    client.force_login(User.objects.create_user(username="job-owner"))
    # Act
    response = _status_of(client, uuid.uuid4())
    # Assert
    assert response.status_code == 404
